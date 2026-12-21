#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <ESP8266WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>

#include <cmath>
#include <cstdint>

#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#endif

namespace {

constexpr char kAccessPointName[] = "Ridgeline-Joystick";
constexpr char kAccessPointPassword[] = "wireless-mouse";
constexpr uint16_t kBroadcastPort = 42100;
constexpr uint16_t kRegistrationPort = 42101;

constexpr uint8_t kMuxS0Pin = 14;  // D5
constexpr uint8_t kMuxS1Pin = 12;  // D6
constexpr uint8_t kMuxS2Pin = 13;  // D7
constexpr uint8_t kMuxS3Pin = 16;  // D0
constexpr uint8_t kSwitchPin = 2;   // D4
constexpr uint8_t kAdcPin = A0;
constexpr uint8_t kOledSdaPin = 4;  // D2
constexpr uint8_t kOledSclPin = 5;  // D1

constexpr uint8_t kAxisXChannel = 1;
constexpr uint8_t kAxisYChannel = 0;
constexpr uint8_t kPacketSize = 12;
constexpr uint16_t kDeadZone = 24;
constexpr uint16_t kSamplePeriodMs = 5;
constexpr uint16_t kDisplayPeriodMs = 16;
constexpr uint16_t kPacketPeriodMs = 10;
constexpr uint8_t kCalibrationSamples = 32;

Adafruit_SSD1306 display(128, 64, &Wire, -1);
WiFiUDP udp;
WiFiUDP registrationUdp;
IPAddress mouseAddress;
bool mouseAddressKnown = false;

uint32_t lastSampleMs = 0;
uint32_t lastDisplayMs = 0;
uint32_t lastPacketMs = 0;
uint16_t sequenceNumber = 0;
int32_t calibrationX = 0;
int32_t calibrationY = 0;
uint16_t centerX = 512;
uint16_t centerY = 512;
float smoothedX = 512.0f;
float smoothedY = 512.0f;
uint8_t calibrationCount = 0;
int16_t lastDeltaX = 0;
int16_t lastDeltaY = 0;
bool lastPressed = false;
bool lastSentPressed = false;
bool displayReady = false;
bool accessPointMode = true;
bool networkReady = false;
bool joystickConnected = false;
bool calibrationComplete = false;
uint16_t lastRawX = 0;
uint16_t lastRawY = 0;
int16_t trailX[3] = {64, 64, 64};
int16_t trailY[3] = {32, 32, 32};

uint16_t readMuxChannel(uint8_t channel) {
  digitalWrite(kMuxS0Pin, (channel & 0x01) != 0);
  digitalWrite(kMuxS1Pin, (channel & 0x02) != 0);
  digitalWrite(kMuxS2Pin, (channel & 0x04) != 0);
  digitalWrite(kMuxS3Pin, (channel & 0x08) != 0);
  delayMicroseconds(8);
  return analogRead(kAdcPin);
}

uint8_t crc8(const uint8_t *data, uint8_t length) {
  uint8_t crc = 0;
  for (uint8_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x80) != 0 ? static_cast<uint8_t>((crc << 1) ^ 0x07)
                              : static_cast<uint8_t>(crc << 1);
    }
  }
  return crc;
}

void sendPacket(int16_t deltaX, int16_t deltaY, bool pressed) {
  if (!networkReady) {
    return;
  }
  uint8_t packet[kPacketSize] = {'R', 'J', 'M', 0x01};
  packet[4] = static_cast<uint8_t>(sequenceNumber);
  packet[5] = static_cast<uint8_t>(sequenceNumber >> 8);
  packet[6] = static_cast<uint8_t>(deltaX);
  packet[7] = static_cast<uint8_t>(deltaX >> 8);
  packet[8] = static_cast<uint8_t>(deltaY);
  packet[9] = static_cast<uint8_t>(deltaY >> 8);
  packet[10] = pressed ? 1 : 0;
  packet[11] = crc8(packet, kPacketSize - 1);

  if (mouseAddressKnown) {
    udp.beginPacket(mouseAddress, kBroadcastPort);
  } else {
    uint32_t localAddress = WiFi.localIP();
    uint32_t subnetMask = WiFi.subnetMask();
    IPAddress broadcast =
        accessPointMode ? IPAddress(192, 168, 4, 255)
                        : IPAddress((localAddress & subnetMask) | ~subnetMask);
    udp.beginPacket(broadcast, kBroadcastPort);
  }
  udp.write(packet, sizeof(packet));
  udp.endPacket();
  ++sequenceNumber;
}

int16_t applyDeadZone(int32_t delta) {
  if (std::abs(delta) <= kDeadZone) {
    return 0;
  }
  const int32_t sign = delta < 0 ? -1 : 1;
  const int32_t magnitude = std::abs(delta) - kDeadZone;
  return static_cast<int16_t>(sign * magnitude);
}

void drawDisplay() {
  if (!displayReady) {
    return;
  }

  display.clearDisplay();
  display.drawRoundRect(0, 0, 128, 64, 3, SSD1306_WHITE);
  const int16_t crosshairX =
      121 - static_cast<int16_t>((static_cast<int32_t>(lastRawX) * 115) / 1023);
  const int16_t crosshairY =
      8 + static_cast<int16_t>((static_cast<int32_t>(lastRawY) * 47) / 1023);

  for (int8_t index = 2; index >= 0; --index) {
    const int16_t radius = index + 1;
    display.drawRect(trailX[index] - radius, trailY[index] - radius,
                     radius * 2 + 1, radius * 2 + 1, SSD1306_WHITE);
  }
  display.fillCircle(crosshairX, crosshairY, 1, SSD1306_WHITE);
  display.drawCircle(crosshairX, crosshairY, 4, SSD1306_WHITE);
  display.drawLine(crosshairX - 7, crosshairY, crosshairX - 3, crosshairY,
                   SSD1306_WHITE);
  display.drawLine(crosshairX + 3, crosshairY, crosshairX + 7, crosshairY,
                   SSD1306_WHITE);
  display.drawLine(crosshairX, crosshairY - 7, crosshairX, crosshairY - 3,
                   SSD1306_WHITE);
  display.drawLine(crosshairX, crosshairY + 3, crosshairX, crosshairY + 7,
                   SSD1306_WHITE);

  trailX[2] = trailX[1];
  trailY[2] = trailY[1];
  trailX[1] = trailX[0];
  trailY[1] = trailY[0];
  trailX[0] = crosshairX;
  trailY[0] = crosshairY;

  const bool animate = (millis() / 120) % 2 == 0;
  const uint8_t barX = static_cast<uint8_t>(18 - (lastRawX * 18 / 1023));
  if (lastRawX >= 1010) {
    display.fillRect(1, crosshairY - 7, 2, 15, SSD1306_WHITE);
    display.fillTriangle(5, crosshairY - 4, 5, crosshairY + 4,
                         animate ? 1 : 3, crosshairY, SSD1306_WHITE);
  } else if (lastRawX <= 13) {
    display.fillRect(125, crosshairY - 7, 2, 15,
                     SSD1306_WHITE);
    display.fillTriangle(123, crosshairY - 4, 123, crosshairY + 4,
                         animate ? 127 : 125, crosshairY, SSD1306_WHITE);
  }
  if (lastRawY <= 13) {
    display.fillRect(crosshairX - barX / 2, 1, barX + 1, 2,
                     SSD1306_WHITE);
    display.fillTriangle(crosshairX - 4, 5, crosshairX + 4, 5, crosshairX,
                         animate ? 1 : 3, SSD1306_WHITE);
  } else if (lastRawY >= 1010) {
    display.fillRect(crosshairX - barX / 2, 61, barX + 1, 2,
                     SSD1306_WHITE);
    display.fillTriangle(crosshairX - 4, 59, crosshairX + 4, 59, crosshairX,
                         animate ? 63 : 61, SSD1306_WHITE);
  }

  display.setTextSize(1);
  if (!joystickConnected) {
    display.setCursor(0, 48);
    display.print(F("WIRE JOYSTICK"));
    display.setCursor(0, 56);
    display.print(F("X="));
    display.print(lastRawX);
    display.setCursor(64, 56);
    display.print(F("Y="));
    display.print(lastRawY);
    display.display();
    return;
  }
  display.setCursor(0, 0);
  display.print(F("X"));
  display.print(lastDeltaX);
  display.setCursor(80, 0);
  display.print(F("Y"));
  display.print(lastDeltaY);
  display.setCursor(0, 56);
  display.print(lastPressed ? F("CLICK") : F("READY"));
  display.setCursor(74, 56);
  display.print(networkReady ? (accessPointMode ? F("AP:ON") : F("LAN:ON"))
                             : F("OFFLINE"));
  display.display();
}

void startNetwork() {
#ifdef RIDGELINE_WIFI_STATION_SSID
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(RIDGELINE_WIFI_STATION_SSID, RIDGELINE_WIFI_STATION_PASSWORD);
  Serial.println(F("Connecting to the local Wi-Fi network"));
  accessPointMode = false;
  return;
#else
  WiFi.mode(WIFI_AP);
  accessPointMode = true;
  if (!WiFi.softAP(kAccessPointName, kAccessPointPassword, 6, false, 2)) {
    Serial.println(F("Failed to start joystick access point"));
  } else {
    Serial.printf("Access point %s is ready at %s\n", kAccessPointName,
                  WiFi.softAPIP().toString().c_str());
  }
  networkReady = true;
#endif
}

void updateNetwork() {
  const int registrationSize = registrationUdp.parsePacket();
  if (registrationSize == 4) {
    char request[4];
    registrationUdp.read(request, sizeof(request));
    if (memcmp(request, "RPM1", sizeof(request)) == 0) {
      mouseAddress = registrationUdp.remoteIP();
      mouseAddressKnown = true;
      Serial.printf("Pi receiver registered at %s\n",
                    mouseAddress.toString().c_str());
    }
  }
  if (accessPointMode) {
    return;
  }
  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected == networkReady) {
    return;
  }
  networkReady = connected;
  if (networkReady) {
    Serial.printf("Connected to Wi-Fi at %s\n",
                  WiFi.localIP().toString().c_str());
  } else {
    Serial.println(F("Wi-Fi link offline; joystick display remains active"));
  }
}

void sampleJoystick() {
  const uint16_t rawX = readMuxChannel(kAxisXChannel);
  const uint16_t rawY = readMuxChannel(kAxisYChannel);
  const bool pressed = digitalRead(kSwitchPin) == LOW;
  lastRawX = rawX;
  lastRawY = rawY;
  if (!calibrationComplete && calibrationCount == 0 &&
      (rawX < 100 || rawX > 923 || rawY < 100 || rawY > 923)) {
    Serial.printf("Axis check: X=%u Y=%u; expected both between 100 and 923\n",
                  rawX, rawY);
  }
  joystickConnected = true;

  if (calibrationCount < kCalibrationSamples) {
    if (rawX < 100 || rawX > 923 || rawY < 100 || rawY > 923) {
      return;
    }
    calibrationX += rawX;
    calibrationY += rawY;
    ++calibrationCount;
    smoothedX = rawX;
    smoothedY = rawY;
    if (calibrationCount == kCalibrationSamples) {
      centerX = static_cast<uint16_t>(calibrationX / kCalibrationSamples);
      centerY = static_cast<uint16_t>(calibrationY / kCalibrationSamples);
      calibrationComplete = true;
      Serial.printf("Calibrated center X=%u Y=%u\n", centerX, centerY);
    }
    return;
  }

  smoothedX = (smoothedX + rawX) / 2.0f;
  smoothedY = (smoothedY + rawY) / 2.0f;
  lastDeltaX =
      applyDeadZone(rawX - static_cast<int32_t>(centerX));
  lastDeltaY =
      applyDeadZone(rawY - static_cast<int32_t>(centerY));
  if (std::abs(rawX - static_cast<int32_t>(centerX)) <= kDeadZone &&
      std::abs(rawY - static_cast<int32_t>(centerY)) <= kDeadZone) {
    centerX = static_cast<uint16_t>(
        (static_cast<uint32_t>(centerX) * 31 + rawX) / 32);
    centerY = static_cast<uint16_t>(
        (static_cast<uint32_t>(centerY) * 31 + rawY) / 32);
  }
  lastPressed = pressed;
  const int16_t packetX = -lastDeltaX;
  const bool clickChanged = lastPressed != lastSentPressed;
  if (clickChanged ||
      millis() - lastPacketMs >= kPacketPeriodMs) {
    lastPacketMs = millis();
    lastSentPressed = lastPressed;
    sendPacket(packetX, lastDeltaY, lastPressed);
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  Serial.println();
  Serial.println(F("Ridgeline wireless joystick booting"));

  pinMode(kMuxS0Pin, OUTPUT);
  pinMode(kMuxS1Pin, OUTPUT);
  pinMode(kMuxS2Pin, OUTPUT);
  pinMode(kMuxS3Pin, OUTPUT);
  pinMode(kSwitchPin, INPUT_PULLUP);

  Wire.begin(kOledSdaPin, kOledSclPin);
  Wire.setClock(400000);
  displayReady = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  if (displayReady) {
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.println(F("RIDGELINE JOYSTICK"));
    display.println();
    display.println(F("Keep stick centered"));
    display.println(F("while calibrating"));
    display.println();
    display.print(F("Wi-Fi: "));
    display.println(kAccessPointName);
    display.display();
  } else {
    Serial.println(F("SSD1306 was not found at 0x3C; continuing without display"));
  }

  WiFi.persistent(false);
  startNetwork();

  udp.begin(kBroadcastPort);
  registrationUdp.begin(kRegistrationPort);
  delay(500);
}

void loop() {
  const uint32_t now = millis();
  updateNetwork();
  if (now - lastSampleMs >= kSamplePeriodMs) {
    lastSampleMs = now;
    sampleJoystick();
  }
  if (now - lastDisplayMs >= kDisplayPeriodMs) {
    lastDisplayMs = now;
    drawDisplay();
  }
  yield();
}
