#include "serial_link.h"

#include <cstdarg>

#include "config.h"

namespace {

// On the ESP32-S3 the board has two USB ports: "USB" (native, Serial) and "COM/UART"
// (USB-UART chip, Serial0). We listen and answer on both, so either cable works.
#if ARDUINO_USB_CDC_ON_BOOT && SOC_UART_NUM > 1
#define CS_TWO_PORTS 1
#else
#define CS_TWO_PORTS 0
#endif

constexpr size_t kMaxFrameSamples = 4096;
constexpr size_t kBatch = 64;          // samples passed on to the audio buffer at a time
constexpr size_t kRxBuffer = 8192;      // bytes; one 8 KB audio frame fits while loop() catches up
constexpr uint32_t kFrameTimeoutMs = 200; // a frame that stops half-way is abandoned

using ReadFn = size_t (*)(uint8_t*, size_t);

struct Port {
  Stream* stream = nullptr;
  ReadFn read = nullptr;           // fast bulk read (one lock per call, not per byte)
  uint32_t last_ms = 0;            // when the last byte arrived
  bool junk = false;               // current text line contains binary bytes -> ignore it
  enum { Text, Magic2, Len1, Len2, Payload } state = Text;
  String line;
  uint16_t len = 0;
  size_t got = 0;                  // payload bytes received so far
  uint8_t lo = 0;                  // first byte of the current sample
  int16_t batch[kBatch];
  size_t nbatch = 0;
};

Port ports[2];
int num_ports = 0;
SemaphoreHandle_t print_lock = nullptr;

void feed(Port& p, uint8_t b) {
  switch (p.state) {
    case Port::Text:
      if (b == 0xA5) {
        p.state = Port::Magic2;
      } else if (b == '\n' || b == '\r') {
        if (p.line.length() && !p.junk) {
          String l = p.line;
          p.line = "";
          handleCommand(l);
        }
        p.line = "";
        p.junk = false;
      } else if (b < 0x20 || b >= 0x7F) {
        p.junk = true;               // not a typed command (e.g. audio bytes after a glitch)
      } else if (p.line.length() < 200) {
        p.line += static_cast<char>(b);
      }
      break;
    case Port::Magic2:
      p.state = b == 0x5A ? Port::Len1 : Port::Text;
      break;
    case Port::Len1:
      p.len = b;
      p.state = Port::Len2;
      break;
    case Port::Len2:
      p.len |= static_cast<uint16_t>(b) << 8;
      p.got = 0;
      p.state = (p.len > 0 && p.len <= kMaxFrameSamples) ? Port::Payload : Port::Text;
      break;
    case Port::Payload:
      // Samples go straight into the audio buffer in small batches (no 8 KB frame copy).
      if ((p.got++ & 1) == 0) {
        p.lo = b;
        break;
      }
      p.batch[p.nbatch++] = static_cast<int16_t>(p.lo | (static_cast<uint16_t>(b) << 8));
      if (p.nbatch == kBatch || p.got == p.len * 2u) {
        handleUsbAudio(p.batch, p.nbatch);
        p.nbatch = 0;
      }
      if (p.got == p.len * 2u) p.state = Port::Text;
      break;
  }
}

size_t readSerial(uint8_t* b, size_t n) { return Serial.read(b, n); }
#if CS_TWO_PORTS
size_t readSerial0(uint8_t* b, size_t n) { return Serial0.read(b, n); }
#endif

void addPort(Stream* s, ReadFn fn) {
  ports[num_ports].stream = s;
  ports[num_ports].read = fn;
  ++num_ports;
}

}  // namespace

void linkBegin() {
  print_lock = xSemaphoreCreateMutex();
  Serial.setRxBufferSize(kRxBuffer);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  // Native USB port: if a computer is attached but nothing reads the port, don't let
  // prints block the cough counter (default would wait up to ~2 s per print).
  Serial.setTxBufferSize(4096);
  Serial.setTxTimeoutMs(5);
#endif
  Serial.begin(CS_SERIAL_BAUD);
  addPort(&Serial, readSerial);
#if CS_TWO_PORTS
  Serial0.setRxBufferSize(kRxBuffer);
  Serial0.begin(CS_SERIAL_BAUD);
  addPort(&Serial0, readSerial0);
#endif
}

void linkPoll() {
  for (int i = 0; i < num_ports; ++i) {
    Port& p = ports[i];
    const uint32_t now = millis();
    if (p.state != Port::Text && now - p.last_ms > kFrameTimeoutMs) {
      p.state = Port::Text;          // frame never finished: resynchronise on the next one
      p.nbatch = 0;
    }
    static uint8_t buf[512];
    int budget = 16384;              // don't starve the rest of loop()
    while (budget > 0) {
      const int avail = p.stream->available();
      if (avail <= 0) break;
      const size_t n = p.read(buf, avail < static_cast<int>(sizeof buf) ? avail : sizeof buf);
      if (n == 0) break;
      p.last_ms = now;
      for (size_t k = 0; k < n; ++k) feed(p, buf[k]);
      budget -= static_cast<int>(n);
    }
  }
}

void linkWrite(const char* text) {
  if (print_lock) xSemaphoreTake(print_lock, portMAX_DELAY);
  for (int i = 0; i < num_ports; ++i) ports[i].stream->print(text);
  if (print_lock) xSemaphoreGive(print_lock);
}

void linkPrintf(const char* fmt, ...) {
  char buf[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof buf, fmt, ap);
  va_end(ap);
  linkWrite(buf);
}
