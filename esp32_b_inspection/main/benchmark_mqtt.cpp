#include "benchmark.h"
#include "mqtt_client.h"
#include "esp_log.h"
#include "esp_netif_sntp.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include <atomic>
#ifdef MCT431_LOCAL_MQTT
#include "mqtt_local.h"
#else
#include "mqtt_local.example.h"
#endif

namespace bench::mqtt {
namespace {
constexpr const char *requests[] = {"mct431/benchmark/esp32b/q0/request",
                                    "mct431/benchmark/esp32b/q1/request"};
constexpr const char *responses[] = {"mct431/benchmark/esp32b/q0/response",
                                     "mct431/benchmark/esp32b/q1/response"};
struct Item {
  uint8_t data[atr::maxRecord];
  size_t len;
};
QueueHandle_t inbox;
esp_mqtt_client_handle_t client;
std::atomic<bool> subscribed{false};
int qos, subscription;
void event(void *, esp_event_base_t, int32_t id, void *raw) {
  auto e = static_cast<esp_mqtt_event_handle_t>(raw);
  switch (id) {
  case MQTT_EVENT_CONNECTED:
    subscription = esp_mqtt_client_subscribe_single(e->client, requests[qos], qos);
    break;
  case MQTT_EVENT_SUBSCRIBED:
    subscribed = subscription >= 0 && e->msg_id == subscription && e->data_len == 1 && e->data &&
                 uint8_t(e->data[0]) == qos;
    if (!subscribed)
      ESP_LOGW("mqtt", "subscription denied or QoS mismatch");
    break;
  case MQTT_EVENT_DISCONNECTED:
  case MQTT_EVENT_ERROR:
    subscribed = false;
    ESP_LOGW("mqtt", "broker unavailable");
    break;
  case MQTT_EVENT_DATA: {
    if (!subscribed || e->retain || e->qos != qos || !e->topic ||
        e->topic_len != int(strlen(requests[qos])) ||
        memcmp(e->topic, requests[qos], e->topic_len) || e->current_data_offset ||
        e->data_len != e->total_data_len || e->data_len < 1 ||
        size_t(e->data_len) > atr::maxRecord) {
      ESP_LOGW("mqtt", "invalid envelope");
      break;
    }
    Item item{};
    item.len = e->data_len;
    memcpy(item.data, e->data, item.len);
    if (xQueueSend(inbox, &item, 0) != pdTRUE)
      ESP_LOGW("mqtt", "inbox full");
    break;
  }
  default:
    break;
  }
}
}
bool ready() { return subscribed.load(); }
void stop() {
  if (client) {
    esp_mqtt_client_destroy(client);
    client = nullptr;
  }
  subscribed = false;
  if (inbox) {
    vQueueDelete(inbox);
    inbox = nullptr;
  }
}
bool start(bool q1) {
  if (!*credentials::host || !*credentials::user || !*credentials::password || !*credentials::ca ||
      !*credentials::clientId) {
    ESP_LOGE("mqtt", "configure mqtt_local.h first");
    return false;
  }
  static bool clockStarted = false;
  if (!clockStarted) {
    esp_sntp_config_t timeConfig = ESP_NETIF_SNTP_DEFAULT_CONFIG(credentials::timeServer);
    if (esp_netif_sntp_init(&timeConfig) != ESP_OK)
      return false;
    clockStarted = true;
  }
  qos = q1 ? 1 : 0;
  inbox = xQueueCreate(8, sizeof(Item));
  if (!inbox)
    return false;
  esp_mqtt_client_config_t cfg{};
  cfg.broker.address.hostname = credentials::host;
  cfg.broker.address.transport = MQTT_TRANSPORT_OVER_SSL;
  cfg.broker.address.port = 8883;
  cfg.broker.verification.certificate = credentials::ca;
  cfg.credentials.username = credentials::user;
  cfg.credentials.client_id = credentials::clientId;
  cfg.credentials.authentication.password = credentials::password;
  cfg.session.protocol_ver = MQTT_PROTOCOL_V_3_1_1;
  cfg.network.reconnect_timeout_ms = 1000;
  cfg.network.timeout_ms = 1000;
  client = esp_mqtt_client_init(&cfg);
  if (!client || esp_mqtt_client_register_event(client, MQTT_EVENT_ANY, event, nullptr) != ESP_OK ||
      esp_mqtt_client_start(client) != ESP_OK) {
    stop();
    return false;
  }
  return true;
}
void poll() {
  Item item;
  for (int i = 0; i < 8 && ready() && xQueueReceive(inbox, &item, 0) == pdTRUE; ++i) {
    auto a = respond(item.data, item.len);
    if (a == Action::disconnect) {
      interrupt();
      return;
    }
    if (a == Action::omit || a == Action::reject)
      continue;
    for (int repeat = a == Action::twice ? 2 : 1; repeat; --repeat)
      if (esp_mqtt_client_enqueue(client, responses[qos], reinterpret_cast<char *>(item.data),
                                  item.len, qos, 0, true) < 0)
        ESP_LOGW("mqtt", "send failed");
  }
}
}
