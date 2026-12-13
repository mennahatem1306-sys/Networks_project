#pragma once
// No ESP32 heap measurements on desktop.
inline unsigned esp_get_minimum_free_heap_size() { return 0; }
