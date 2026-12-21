#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <SPI.h>
#include <WiFiUdp.h>
#include <mcp2515.h>

#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#else
#error "wifi_secrets.h is required for the wireless OBD-II bridge"
#endif

namespace {

constexpr uint8_t kCanCsPin = 15;  // NodeMCU D8 -> HAT CE_0
constexpr uint8_t kResponseTimeoutMs = 250;
constexpr uint8_t kFrameTimeoutMs = 100;
constexpr uint16_t kFunctionalRequestId = 0x7DF;
constexpr uint16_t kPhysicalRequestId = 0x7E0;
constexpr uint32_t kExtendedRequestId = 0x80000000UL | 0x18DB33F1UL;
constexpr uint16_t kTcpPort = 42102;
constexpr uint16_t kDiscoveryPort = 42103;
constexpr uint8_t kFlowControlFrame = 0x30;
constexpr size_t kMaxSerialLine = 96;
constexpr size_t kMaxObdPayload = 128;
uint32_t preferredRequestId = 0;

MCP2515 can(kCanCsPin);
bool canReady = false;
char serialLine[kMaxSerialLine];
size_t serialLineLength = 0;
WiFiServer server(kTcpPort);
WiFiClient client;
WiFiUDP discovery;
char clientLine[kMaxSerialLine];
size_t clientLineLength = 0;

struct ObdResponse {
  bool ok = false;
  uint32_t ecuId = 0;
  uint8_t data[kMaxObdPayload] = {};
  size_t length = 0;
  const char *error = "timeout";
};

bool isHex(char value) {
  return (value >= '0' && value <= '9') ||
         (value >= 'A' && value <= 'F') ||
         (value >= 'a' && value <= 'f');
}

int8_t hexNibble(char value) {
  if (value >= '0' && value <= '9') {
    return static_cast<int8_t>(value - '0');
  }
  if (value >= 'A' && value <= 'F') {
    return static_cast<int8_t>(value - 'A' + 10);
  }
  if (value >= 'a' && value <= 'f') {
    return static_cast<int8_t>(value - 'a' + 10);
  }
  return -1;
}

const char *skipSpaces(const char *text) {
  while (*text == ' ' || *text == '\t') {
    ++text;
  }
  return text;
}

bool parseHexByte(const char *&cursor, uint8_t &value) {
  cursor = skipSpaces(cursor);
  if (!isHex(cursor[0]) || !isHex(cursor[1])) {
    return false;
  }
  value = static_cast<uint8_t>((hexNibble(cursor[0]) << 4) |
                               hexNibble(cursor[1]));
  cursor += 2;
  return cursor[0] == '\0' || cursor[0] == ' ' || cursor[0] == '\t';
}

bool tokenEquals(const char *start, const char *end, const char *expected) {
  const size_t length = static_cast<size_t>(end - start);
  if (length != strlen(expected)) {
    return false;
  }
  return strncmp(start, expected, length) == 0;
}

bool sendRequest(uint32_t requestId, const uint8_t *request,
                 uint8_t requestLength) {
  struct can_frame frame = {};
  frame.can_id = requestId;
  frame.can_dlc = 8;
  frame.data[0] = requestLength;
  memcpy(frame.data + 1, request, requestLength);
  for (uint8_t index = requestLength + 1; index < 8; ++index) {
    frame.data[index] = 0x00;
  }
  for (uint8_t attempt = 0; attempt < 20; ++attempt) {
    if (can.sendMessage(&frame) == MCP2515::ERROR_OK) {
      return true;
    }
    delay(5);
    yield();
  }
  return false;
}

MCP2515::ERROR readFrame(struct can_frame &frame, uint32_t timeoutMs) {
  const uint32_t startedAt = millis();
  MCP2515::ERROR result;
  do {
    result = can.readMessage(&frame);
    if (result == MCP2515::ERROR_OK) {
      return result;
    }
    yield();
  } while (millis() - startedAt < timeoutMs);
  return result;
}

bool sendFlowControl(uint32_t ecuId) {
  struct can_frame frame = {};
  if (ecuId > 0x7FF) {
    frame.can_id = 0x80000000UL | 0x18DA0000UL |
                   ((ecuId & 0xFF) << 8) | 0xF1;
  } else {
    frame.can_id = ecuId - 8;
  }
  frame.can_dlc = 8;
  frame.data[0] = kFlowControlFrame;
  frame.data[1] = 0x00;
  frame.data[2] = 0x00;
  frame.data[3] = 0xCC;
  frame.data[4] = 0xCC;
  frame.data[5] = 0xCC;
  frame.data[6] = 0xCC;
  frame.data[7] = 0xCC;
  for (uint8_t attempt = 0; attempt < 20; ++attempt) {
    if (can.sendMessage(&frame) == MCP2515::ERROR_OK) {
      return true;
    }
    delay(5);
    yield();
  }
  return false;
}

bool matchesRequest(const uint8_t *request, size_t requestLength,
                    const uint8_t *payload) {
  return requestLength <= 7 && payload[0] == (request[0] + 0x40) &&
         (requestLength < 2 || payload[1] == request[1]);
}

ObdResponse requestObd(const uint8_t *request, size_t requestLength) {
  static constexpr uint32_t requestIds[] = {
      kPhysicalRequestId, kFunctionalRequestId, kExtendedRequestId};
  ObdResponse response;

  struct can_frame frame = {};
  for (uint8_t attempt = 0; attempt < 3; ++attempt) {
    uint32_t requestId = requestIds[attempt];
    if (preferredRequestId != 0) {
      uint8_t preferredIndex = 0;
      for (; preferredIndex < 3 && requestIds[preferredIndex] != preferredRequestId;
           ++preferredIndex) {
      }
      requestId = requestIds[(preferredIndex + attempt) % 3];
    }
    if (!sendRequest(requestId, request, requestLength)) {
      response.error = "send_failed";
      return response;
    }

    const uint32_t startedAt = millis();
    while (millis() - startedAt < kResponseTimeoutMs) {
      if (readFrame(frame, kFrameTimeoutMs) != MCP2515::ERROR_OK) {
        continue;
      }
      const uint32_t diagnosticId = frame.can_id & 0x1FFFFFFFUL;
      const bool diagnosticResponse =
          ((diagnosticId >= 0x700 && diagnosticId <= 0x7FF) ||
           (diagnosticId >= 0x18DAF100UL && diagnosticId <= 0x18DAF1FFUL));
      if (!diagnosticResponse || frame.can_dlc == 0) {
      continue;
      }

      const uint8_t frameType = frame.data[0] >> 4;
      if (frameType == 0) {
      const size_t length = frame.data[0] & 0x0F;
      if (length > 7 ||
          length > static_cast<size_t>(frame.can_dlc) - 1 ||
          length > requestLength + 6 ||
          !matchesRequest(request, requestLength, frame.data + 1)) {
        continue;
      }
      memcpy(response.data, frame.data + 1, length);
      response.length = length;
      response.ecuId = diagnosticId;
      response.ok = true;
      preferredRequestId = requestId;
      return response;
      }

      if (frameType != 1) {
      continue;
      }
      const size_t totalLength =
        ((static_cast<size_t>(frame.data[0]) & 0x0F) << 8) | frame.data[1];
      if (frame.can_dlc < 8 || totalLength < requestLength + 1 ||
        totalLength > kMaxObdPayload ||
        !matchesRequest(request, requestLength, frame.data + 2)) {
        continue;
      }

      response.ecuId = diagnosticId;
      memcpy(response.data, frame.data + 2, 6);
      response.length = 6;
      if (!sendFlowControl(response.ecuId)) {
      response.error = "flow_control_failed";
      return response;
      }

      uint8_t expectedSequence = 1;
      uint32_t frameStartedAt = millis();
      while (response.length < totalLength &&
           millis() - frameStartedAt < kResponseTimeoutMs) {
      if (readFrame(frame, kFrameTimeoutMs) != MCP2515::ERROR_OK) {
        continue;
      }
      const uint32_t frameId = frame.can_id & 0x1FFFFFFFUL;
      if (frameId != response.ecuId || (frame.data[0] >> 4) != 2 ||
          (frame.data[0] & 0x0F) != expectedSequence) {
        continue;
      }
      size_t chunkLength = min(totalLength - response.length,
                               static_cast<size_t>(frame.can_dlc - 1));
      memcpy(response.data + response.length, frame.data + 1, chunkLength);
      response.length += chunkLength;
      expectedSequence = (expectedSequence + 1) & 0x0F;
      frameStartedAt = millis();
      }
      if (response.length == totalLength) {
      preferredRequestId = requestId;
      response.ok = true;
      return response;
      }
      response.error = "incomplete_message";
      return response;
    }
  }
  response.error = "timeout";
  return response;
}

void printHex(Print &output, const uint8_t *data, size_t length) {
  for (size_t index = 0; index < length; ++index) {
    if (index != 0) {
      output.write(' ');
    }
    if (data[index] < 0x10) {
      output.write('0');
    }
    output.print(data[index], HEX);
  }
}

void printResponse(Print &output, const ObdResponse &response) {
  if (!response.ok) {
    output.print(F("ERR "));
    output.println(response.error);
    return;
  }
  output.print(F("OK ECU="));
  output.print(response.ecuId, HEX);
  output.print(F(" DATA="));
  printHex(output, response.data, response.length);
  output.println();
}

void handleQuery(Print &output, const char *cursor) {
  if (!canReady) {
    output.println(F("ERR can_not_ready"));
    return;
  }

  uint8_t request[7] = {};
  size_t requestLength = 0;
  while (*skipSpaces(cursor) != '\0' && requestLength < sizeof(request)) {
    if (!parseHexByte(cursor, request[requestLength])) {
      output.println(F("ERR invalid_hex"));
      return;
    }
    ++requestLength;
  }
  if (requestLength == 0 || *skipSpaces(cursor) != '\0') {
    output.println(F("ERR request_length"));
    return;
  }
  if (request[0] != 0x01 && request[0] != 0x03 && request[0] != 0x09) {
    output.println(F("ERR read_only_modes_are_01_03_09"));
    return;
  }
  if ((request[0] == 0x01 || request[0] == 0x09) && requestLength < 2) {
    output.println(F("ERR pid_required"));
    return;
  }
  printResponse(output, requestObd(request, requestLength));
}

void handleLine(Print &output, const char *line) {
  line = skipSpaces(line);
  const char *separator = line;
  while (*separator != '\0' && *separator != ' ' && *separator != '\t') {
    ++separator;
  }
  if (tokenEquals(line, separator, "PING")) {
    output.println(F("PONG RIDGELINE-OBD2"));
  } else if (tokenEquals(line, separator, "STATUS")) {
    output.print(F("OK can="));
    output.print(canReady ? F("ready") : F("error"));
    output.print(F(" eflg="));
    output.print(can.getErrorFlags(), HEX);
    output.print(F(" intf="));
    output.print(can.getInterrupts(), HEX);
    output.print(F(" ip="));
    output.print(WiFi.localIP());
    output.println();
  } else if (tokenEquals(line, separator, "SNIFF")) {
    if (!canReady) {
      output.println(F("ERR can_not_ready"));
      return;
    }
    struct can_frame frame = {};
    const uint32_t startedAt = millis();
    uint8_t frames = 0;
    while (millis() - startedAt < 1000 && frames < 8) {
      if (can.readMessage(&frame) == MCP2515::ERROR_OK) {
        output.print(F("FRAME id="));
        output.print(frame.can_id, HEX);
        output.print(F(" dlc="));
        output.print(frame.can_dlc);
        output.print(F(" data="));
        printHex(output, frame.data, frame.can_dlc);
        output.println();
        ++frames;
      }
      yield();
    }
    output.print(F("OK sniffed="));
    output.println(frames);
  } else if (tokenEquals(line, separator, "Q")) {
    handleQuery(output, separator);
  } else {
    output.println(F("ERR unknown_command"));
  }
}

bool initializeCan() {
  SPI.begin();
  if (can.reset() != MCP2515::ERROR_OK ||
      can.setBitrate(CAN_500KBPS, MCP_16MHZ) != MCP2515::ERROR_OK ||
      can.setNormalMode() != MCP2515::ERROR_OK) {
    return false;
  }
  return true;
}

void startNetwork() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.persistent(false);
  WiFi.begin(RIDGELINE_WIFI_STATION_SSID, RIDGELINE_WIFI_STATION_PASSWORD);
  Serial.print(F("Connecting to Wi-Fi "));
  Serial.println(RIDGELINE_WIFI_STATION_SSID);
}

void serviceDiscovery() {
  if (discovery.parsePacket() == 7) {
    char request[7];
    discovery.read(request, sizeof(request));
    if (memcmp(request, "RDGOBD1", sizeof(request)) == 0) {
      discovery.beginPacket(discovery.remoteIP(), discovery.remotePort());
      discovery.print(F("RIDGELINE-OBD2 42102"));
      discovery.endPacket();
    }
  }
}

void serviceNetwork() {
  if (!WiFi.isConnected()) {
    return;
  }
  serviceDiscovery();
  if (!client || !client.connected()) {
    WiFiClient incoming = server.accept();
    if (incoming) {
      client = incoming;
      client.setTimeout(kResponseTimeoutMs + 50);
      clientLineLength = 0;
    }
  }
  while (client && client.connected() && client.available()) {
    const char value = static_cast<char>(client.read());
    if (value == '\r' || value == '\n') {
      if (clientLineLength != 0) {
        clientLine[clientLineLength] = '\0';
        handleLine(client, clientLine);
        clientLineLength = 0;
      }
    } else if (clientLineLength + 1 < sizeof(clientLine)) {
      clientLine[clientLineLength++] = value;
    } else {
      client.println(F("ERR command_too_long"));
      clientLineLength = 0;
    }
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 1000) {
    delay(10);
  }
  pinMode(kCanCsPin, OUTPUT);
  digitalWrite(kCanCsPin, HIGH);
  canReady = initializeCan();
  startNetwork();
  server.begin();
  discovery.begin(kDiscoveryPort);
  Serial.println(F("RIDGELINE OBD2 READY"));
  Serial.print(F("CAN "));
  Serial.println(canReady ? F("READY 500K") : F("ERROR"));
}

void loop() {
  while (Serial.available()) {
    const char value = static_cast<char>(Serial.read());
    if (value == '\r' || value == '\n') {
      if (serialLineLength != 0) {
        serialLine[serialLineLength] = '\0';
        handleLine(Serial, serialLine);
        serialLineLength = 0;
      }
    } else if (serialLineLength + 1 < sizeof(serialLine)) {
      serialLine[serialLineLength++] = value;
    } else {
      Serial.println(F("ERR command_too_long"));
      serialLineLength = 0;
    }
  }
  serviceNetwork();
  yield();
}
