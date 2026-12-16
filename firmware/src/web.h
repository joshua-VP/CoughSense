// Wi-Fi hotspot + the device's own web page (settings, live count, phone microphone).
#pragma once

#include <Arduino.h>

bool webBegin(const char* ssid, const char* password);
bool webHttps();          // true if the page is served over https (phone mic allowed)
int webClients();         // stations connected to the hotspot

// Implemented in main.cpp
size_t deviceStatusJson(char* buf, size_t cap, uint32_t since);
bool deviceSet(const String& key, const String& value, String* error);
void deviceNewSession();
void devicePhoneAudio(const int16_t* samples, size_t n);
