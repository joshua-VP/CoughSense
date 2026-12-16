// USB serial: text commands (type 'help' in the serial monitor) and the binary
// audio frames sent by scripts/esp32_feed.py ("Laptop file over USB" mode).
//
// Audio frame: 0xA5 0x5A, uint16 sample count (little endian), int16 samples (LE).
// Text lines never contain the byte 0xA5, so both can share one port.
#pragma once

#include <Arduino.h>

void linkBegin();
void linkPoll();                                   // call often from loop()
void linkPrintf(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void linkWrite(const char* text);

// Implemented in main.cpp
void handleCommand(const String& line);
void handleUsbAudio(const int16_t* samples, size_t n);
