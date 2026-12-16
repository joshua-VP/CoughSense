#include "web.h"

#include <WiFi.h>
#include <esp_http_server.h>

#include "web_page.h"

#if __has_include("generated/tls_cert.h")
#include <esp_https_server.h>

#include "generated/tls_cert.h"
#define CS_HTTPS 1
#else
#define CS_HTTPS 0   // run scripts/export_firmware.py to create the certificate
#endif

namespace {

httpd_handle_t server = nullptr;      // the page (https if a certificate exists)
httpd_handle_t redirect = nullptr;    // http://192.168.4.1 -> https://192.168.4.1
char status_buf[4096];
uint8_t ws_buf[8192];
uint32_t audio_frames = 0;

esp_err_t sendStatus(httpd_req_t* req, uint32_t since) {
  const size_t n = deviceStatusJson(status_buf, sizeof status_buf, since);
  httpd_ws_frame_t f = {};
  f.type = HTTPD_WS_TYPE_TEXT;
  f.payload = reinterpret_cast<uint8_t*>(status_buf);
  f.len = n;
  return httpd_ws_send_frame(req, &f);
}

// Web socket - the page needs only this one connection (each TLS connection costs
// ~33 KB of RAM). Binary frames = phone microphone audio (16 kHz int16). Text frames:
//   "s <n>"            status request (n = first window index the chart still needs)
//   "set <key> <val>"  change a setting, "reset" = new session (both answer with status)
esp_err_t wsHandler(httpd_req_t* req) {
  if (req->method == HTTP_GET) return ESP_OK;   // handshake
  httpd_ws_frame_t f = {};
  esp_err_t err = httpd_ws_recv_frame(req, &f, 0);
  if (err != ESP_OK) return err;
  if (f.len > sizeof ws_buf) return ESP_FAIL;
  f.payload = ws_buf;
  if (f.len && (err = httpd_ws_recv_frame(req, &f, f.len)) != ESP_OK) return err;
  if (f.type == HTTPD_WS_TYPE_BINARY) {
    devicePhoneAudio(reinterpret_cast<const int16_t*>(ws_buf), f.len / 2);
    ++audio_frames;
    return ESP_OK;
  }
  if (f.type != HTTPD_WS_TYPE_TEXT || f.len == 0) return ESP_OK;
  ws_buf[f.len < sizeof ws_buf ? f.len : sizeof ws_buf - 1] = 0;
  const char* text = reinterpret_cast<char*>(ws_buf);
  if (text[0] == 's' && (text[1] == ' ' || text[1] == 0)) {
    return sendStatus(req, f.len > 2 ? strtoul(text + 2, nullptr, 10) : 0);
  }
  if (strncmp(text, "set ", 4) == 0) {
    String rest(text + 4), error;
    const int sp = rest.indexOf(' ');
    if (sp > 0) deviceSet(rest.substring(0, sp), rest.substring(sp + 1), &error);
    return sendStatus(req, UINT32_MAX);
  }
  if (strcmp(text, "reset") == 0) {
    deviceNewSession();
    return sendStatus(req, UINT32_MAX);
  }
  return ESP_OK;
}

esp_err_t pageHandler(httpd_req_t* req) {
  httpd_resp_set_type(req, "text/html; charset=utf-8");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, kWebPage, HTTPD_RESP_USE_STRLEN);
}

esp_err_t statusHandler(httpd_req_t* req) {
  const size_t n = deviceStatusJson(status_buf, sizeof status_buf, 0);
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, status_buf, n);
}

// /api/set?key=mic&value=phone   and   /api/reset
esp_err_t setHandler(httpd_req_t* req) {
  char query[128] = {}, key[24] = {}, value[24] = {};
  String error;
  bool ok = httpd_req_get_url_query_str(req, query, sizeof query) == ESP_OK &&
            httpd_query_key_value(query, "key", key, sizeof key) == ESP_OK &&
            httpd_query_key_value(query, "value", value, sizeof value) == ESP_OK;
  if (!ok) error = "use /api/set?key=...&value=...";
  else ok = deviceSet(String(key), String(value), &error);
  httpd_resp_set_type(req, "application/json");
  if (!ok) {
    httpd_resp_set_status(req, "400 Bad Request");
    String body = "{\"ok\":false,\"error\":\"" + error + "\"}";
    return httpd_resp_send(req, body.c_str(), body.length());
  }
  return httpd_resp_send(req, "{\"ok\":true}", HTTPD_RESP_USE_STRLEN);
}

esp_err_t resetHandler(httpd_req_t* req) {
  deviceNewSession();
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, "{\"ok\":true}", HTTPD_RESP_USE_STRLEN);
}

esp_err_t redirectHandler(httpd_req_t* req) {
  httpd_resp_set_status(req, "302 Found");
  httpd_resp_set_hdr(req, "Location", "https://192.168.4.1/");
  return httpd_resp_send(req, "Use https://192.168.4.1/", HTTPD_RESP_USE_STRLEN);
}

void registerPage(httpd_handle_t h) {
  httpd_uri_t uris[] = {
      {"/", HTTP_GET, pageHandler, nullptr, false, false, nullptr},
      {"/api/status", HTTP_GET, statusHandler, nullptr, false, false, nullptr},
      {"/api/set", HTTP_GET, setHandler, nullptr, false, false, nullptr},
      {"/api/reset", HTTP_GET, resetHandler, nullptr, false, false, nullptr},
      {"/ws", HTTP_GET, wsHandler, nullptr, true, false, nullptr},
  };
  for (auto& u : uris) httpd_register_uri_handler(h, &u);
}

}  // namespace

bool webHttps() { return CS_HTTPS; }

int webClients() { return WiFi.softAPgetStationNum(); }

bool webBegin(const char* ssid, const char* password) {
  WiFi.mode(WIFI_AP);
  if (!WiFi.softAP(ssid, password)) return false;   // address 192.168.4.1
  WiFi.setSleep(false);

#if CS_HTTPS
  httpd_ssl_config_t conf = HTTPD_SSL_CONFIG_DEFAULT();
  conf.servercert = reinterpret_cast<const uint8_t*>(kTlsCertPem);
  conf.servercert_len = sizeof(kTlsCertPem);          // PEM length includes the final 0
  conf.prvtkey_pem = reinterpret_cast<const uint8_t*>(kTlsKeyPem);
  conf.prvtkey_len = sizeof(kTlsKeyPem);
  conf.httpd.max_open_sockets = 3;                   // each TLS connection costs RAM
  conf.httpd.lru_purge_enable = true;
  if (httpd_ssl_start(&server, &conf) != ESP_OK) return false;
  registerPage(server);

  httpd_config_t rconf = HTTPD_DEFAULT_CONFIG();
  rconf.server_port = 80;
  rconf.ctrl_port = 32770;
  rconf.max_open_sockets = 2;
  rconf.stack_size = 3072;
  rconf.lru_purge_enable = true;
  rconf.uri_match_fn = httpd_uri_match_wildcard;
  if (httpd_start(&redirect, &rconf) == ESP_OK) {
    httpd_uri_t any = {"/*", HTTP_GET, redirectHandler, nullptr, false, false, nullptr};
    httpd_register_uri_handler(redirect, &any);
  }
#else
  httpd_config_t conf = HTTPD_DEFAULT_CONFIG();
  conf.max_open_sockets = 4;
  conf.lru_purge_enable = true;
  conf.stack_size = 6144;
  if (httpd_start(&server, &conf) != ESP_OK) return false;
  registerPage(server);
#endif
  return true;
}
