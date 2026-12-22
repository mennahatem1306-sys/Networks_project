#pragma once
// Copy to mqtt_local.h locally. Never commit the populated file or built firmware.
namespace credentials {
constexpr char timeServer[]="pool.ntp.org"; // Or a reachable lab NTP server
constexpr char host[]=""; // DNS name matching the broker certificate
constexpr char user[]="";
constexpr char password[]="";
constexpr char clientId[]="mct431-esp32b";
constexpr char ca[]=R"PEM()PEM"; // Paste trusted CA PEM between the parentheses.
}
