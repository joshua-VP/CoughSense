// Audio ring buffer: the hand-over point between the audio sources (I2S mic task,
// phone web socket, USB serial) and the model task. Holds the last 1.5 s of 16 kHz
// int16 audio. Only the currently selected source may write (others are ignored).
#pragma once

#include <Arduino.h>

#include "config.h"

enum class AudioSource : uint8_t { None = 0, External = 1, Phone = 2, Usb = 3 };

inline const char* sourceName(AudioSource s) {
  switch (s) {
    case AudioSource::External: return "external";
    case AudioSource::Phone: return "phone";
    case AudioSource::Usb: return "usb";
    default: return "none";
  }
}

class AudioRing {
 public:
  void begin() {
    data_ = static_cast<int16_t*>(heap_caps_malloc(CS_RING_SAMPLES * sizeof(int16_t),
                                                   MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    reset();
  }
  bool ok() const { return data_ != nullptr; }

  void setSource(AudioSource s) {
    portENTER_CRITICAL(&mux_);
    source_ = s;
    portEXIT_CRITICAL(&mux_);
  }
  AudioSource source() const { return source_; }

  // Appends samples if `from` is the active source. Returns false if ignored.
  bool push(AudioSource from, const int16_t* samples, size_t n) {
    if (!data_ || from != source_) return false;
    portENTER_CRITICAL(&mux_);
    uint32_t w = written_;
    for (size_t i = 0; i < n; ++i) {
      data_[w % CS_RING_SAMPLES] = samples[i];
      ++w;
    }
    written_ = w;
    last_push_ms_ = millis();
    portEXIT_CRITICAL(&mux_);
    return true;
  }

  // Back to an empty buffer: sample counting (= session time) starts again at 0.
  void reset() {
    portENTER_CRITICAL(&mux_);
    written_ = 0;
    portEXIT_CRITICAL(&mux_);
  }

  uint32_t written() const { return written_; }   // total samples since reset
  uint32_t lastPushMs() const { return last_push_ms_; }
  const int16_t* data() const { return data_; }

 private:
  int16_t* data_ = nullptr;
  volatile uint32_t written_ = 0;
  volatile uint32_t last_push_ms_ = 0;
  volatile AudioSource source_ = AudioSource::None;
  portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
};

extern AudioRing g_ring;
