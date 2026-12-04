/*
 * B1 -- Web Control Panel Served by the Arduino (MQTT edition)
 * ------------------------------------------------------------
 * The Nano 33 IoT hosts its own web page. The page shows live
 * telemetry (temp, humidity, button states, relay/buzzer/servo/LED
 * state) received from the Pico W over MQTT, and lets you send
 * commands from the browser -- which get published as MQTT
 * messages to the Pico W. No UART link to the Pico anymore.
 *
 * Libraries required (Arduino IDE Library Manager):
 *   - WiFiNINA
 *   - Arduino_JSON
 *   - PubSubClient (by Nick O'Leary)
 *
 * Broker: test.mosquitto.org (public, no account needed). Make sure
 * TOPIC_BASE below matches exactly what you set in pico_mqtt_main.py
 * on the Pico W.
 * ------------------------------------------------------------
 */

#include <WiFiNINA.h>
#define MQTT_MAX_PACKET_SIZE 512   // must be set BEFORE including PubSubClient.h
#include <PubSubClient.h>
#include <Arduino_JSON.h>

// ---------------- CONFIG ----------------
const char* ssid = "WLAN2";
const char* pass = "32516285996526585712";

const char* MQTT_BROKER = "test.mosquitto.org";
const int   MQTT_PORT   = 1883;

// Must match TOPIC_BASE in pico_mqtt_main.py exactly.
const char* TOPIC_BASE = "iem/xplorer/CHANGE_ME_b1";
// -----------------------------------------

String CMD_TOPIC;
String STATE_TOPIC;
String STATUS_TOPIC;

WiFiServer server(80);
WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);

// Latest telemetry received from the Pico W, kept as raw JSON text
// so we can just forward it straight to the browser.
String latestTelemetry = "{\"temp\":null,\"humidity\":null,\"btn1\":0,\"btn2\":0,\"btn3\":0,\"relay\":0,\"buzzer\":0,\"servo\":0,\"led\":0}";
String picoStatus = "unknown";  // "online" / "offline" / "unknown"

void connectWiFi() {
  Serial.print("Connecting to WiFi");
  WiFi.begin(ssid, pass);
  while (WiFi.status() != WL_CONNECTED) {
    delay(400);
    Serial.print(".");
  }
  Serial.println(" Connected!");
  Serial.print("Control panel: http://");
  Serial.println(WiFi.localIP());
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  String topicStr(topic);
  String msg;
  msg.reserve(length);
  for (unsigned int i = 0; i < length; i++) msg += (char)payload[i];

  if (topicStr == STATE_TOPIC) {
    latestTelemetry = msg;
  } else if (topicStr == STATUS_TOPIC) {
    picoStatus = msg;
  }
}

void connectMQTT() {
  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
  mqttClient.setCallback(mqttCallback);

  while (!mqttClient.connected()) {
    Serial.print("Connecting to MQTT broker...");
    String clientId = "nano33iot-" + String(WiFi.macAddress());
    if (mqttClient.connect(clientId.c_str())) {
      Serial.println(" connected!");
      mqttClient.subscribe(STATE_TOPIC.c_str());
      mqttClient.subscribe(STATUS_TOPIC.c_str());
    } else {
      Serial.print(" failed, rc=");
      Serial.print(mqttClient.state());
      Serial.println(" -- retrying in 2s");
      delay(2000);
    }
  }
}

void sendCommandToPico(const String& cmd) {
  mqttClient.publish(CMD_TOPIC.c_str(), cmd.c_str());
  Serial.print("-> Pico (MQTT): ");
  Serial.println(cmd);
}

const char* PAGE_HTML =
  "<!doctype html><html><head><meta charset='utf-8'>"
  "<title>XPLORER Control Panel</title>"
  "<style>"
  "body{font-family:sans-serif;background:#f4f6f8;margin:0;padding:24px;}"
  "h1{color:#1f4e79;}"
  ".card{background:white;border-radius:10px;padding:18px 22px;max-width:420px;"
  "box-shadow:0 1px 4px rgba(0,0,0,0.1);margin-bottom:16px;}"
  ".row{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #eee;}"
  "button{padding:10px 18px;margin-right:10px;border:none;border-radius:6px;"
  "font-size:14px;cursor:pointer;color:white;}"
  ".on{background:#4caf50;} .off{background:#c0392b;}"
  ".status{font-size:12px;color:#888;margin-top:10px;}"
  ".badge{font-size:12px;padding:2px 8px;border-radius:10px;color:white;}"
  ".badge-online{background:#4caf50;} .badge-offline{background:#c0392b;} .badge-unknown{background:#999;}"
  "</style></head><body>"
  "<h1>XPLORER Control Panel <span class='badge' id='picoBadge'>--</span></h1>"
  "<div class='card'>"
  "<h3>Telemetry</h3>"
  "<div class='row'><span>Temperature</span><span id='temp'>--</span></div>"
  "<div class='row'><span>Humidity</span><span id='humidity'>--</span></div>"
  "<div class='row'><span>Button 1</span><span id='btn1'>--</span></div>"
  "<div class='row'><span>Button 2</span><span id='btn2'>--</span></div>"
  "<div class='row'><span>Button 3</span><span id='btn3'>--</span></div>"
  "<div class='status' id='status'>loading...</div>"
  "</div>"
  "<div class='card'>"
  "<h3>Relay</h3>"
  "<button class='on' onclick=\"send('RELAY_ON')\">ON</button>"
  "<button class='off' onclick=\"send('RELAY_OFF')\">OFF</button>"
  "<span id='relayState' style='margin-left:12px;'></span>"
  "</div>"
  "<div class='card'>"
  "<h3>Buzzer</h3>"
  "<button class='on' onclick=\"send('BUZZER_ON')\">ON</button>"
  "<button class='off' onclick=\"send('BUZZER_OFF')\">OFF</button>"
  "<span id='buzzerState' style='margin-left:12px;'></span>"
  "</div>"
  "<div class='card'>"
  "<h3>Servo</h3>"
  "<button class='on' onclick=\"send('SERVO_ON')\">OPEN (180&deg;)</button>"
  "<button class='off' onclick=\"send('SERVO_OFF')\">CLOSE (0&deg;)</button>"
  "<span id='servoState' style='margin-left:12px;'></span>"
  "</div>"
  "<div class='card'>"
  "<h3>LEDs</h3>"
  "<button class='on' onclick=\"send('LED_ON')\">ON</button>"
  "<button class='off' onclick=\"send('LED_OFF')\">OFF</button>"
  "<span id='ledState' style='margin-left:12px;'></span>"
  "</div>"
  "<script>"
  "async function refresh(){"
  "  const r = await fetch('/api/state'); const d = await r.json();"
  "  document.getElementById('temp').textContent = (d.temp===null?'--':d.temp+' C');"
  "  document.getElementById('humidity').textContent = (d.humidity===null?'--':d.humidity+' %');"
  "  document.getElementById('btn1').textContent = d.btn1 ? 'pressed' : '-';"
  "  document.getElementById('btn2').textContent = d.btn2 ? 'pressed' : '-';"
  "  document.getElementById('btn3').textContent = d.btn3 ? 'pressed' : '-';"
  "  document.getElementById('relayState').textContent = d.relay ? 'ON' : 'OFF';"
  "  document.getElementById('buzzerState').textContent = d.buzzer ? 'ON' : 'OFF';"
  "  document.getElementById('servoState').textContent = d.servo ? 'OPEN' : 'CLOSED';"
  "  document.getElementById('ledState').textContent = d.led ? 'ON' : 'OFF';"
  "  document.getElementById('status').textContent = 'updated ' + new Date().toLocaleTimeString();"
  "  const badge = document.getElementById('picoBadge');"
  "  badge.textContent = d.pico_status;"
  "  badge.className = 'badge badge-' + d.pico_status;"
  "}"
  "async function send(cmd){ await fetch('/api/cmd?c=' + cmd); refresh(); }"
  "refresh(); setInterval(refresh, 2000);"
  "</script>"
  "</body></html>";

void handleClient(WiFiClient& client) {
  String requestLine = "";
  unsigned long t0 = millis();
  while (client.connected() && millis() - t0 < 2000) {
    if (client.available()) {
      char c = client.read();
      requestLine += c;
      if (requestLine.endsWith("\r\n\r\n") || (requestLine.indexOf('\n') != -1 && !client.available())) {
        break;
      }
    }
  }

  int firstLineEnd = requestLine.indexOf('\n');
  String firstLine = firstLineEnd == -1 ? requestLine : requestLine.substring(0, firstLineEnd);

  if (firstLine.indexOf("GET /api/state") != -1) {
    // Splice the Pico's connection status into the JSON we already have.
    String body = latestTelemetry;
    body.remove(body.length() - 1);  // drop trailing '}'
    body += ",\"pico_status\":\"" + picoStatus + "\"}";

    client.println("HTTP/1.1 200 OK");
    client.println("Content-Type: application/json");
    client.println("Connection: close");
    client.println();
    client.println(body);

  } else if (firstLine.indexOf("GET /api/cmd?c=RELAY_ON") != -1) {
    sendCommandToPico("RELAY_ON");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=RELAY_OFF") != -1) {
    sendCommandToPico("RELAY_OFF");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=BUZZER_ON") != -1) {
    sendCommandToPico("BUZZER_ON");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=BUZZER_OFF") != -1) {
    sendCommandToPico("BUZZER_OFF");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=SERVO_ON") != -1) {
    sendCommandToPico("SERVO_ON");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=SERVO_OFF") != -1) {
    sendCommandToPico("SERVO_OFF");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=LED_ON") != -1) {
    sendCommandToPico("LED_ON");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else if (firstLine.indexOf("GET /api/cmd?c=LED_OFF") != -1) {
    sendCommandToPico("LED_OFF");
    client.println("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nok");

  } else {
    client.println("HTTP/1.1 200 OK");
    client.println("Content-Type: text/html");
    client.println("Connection: close");
    client.println();
    client.println(PAGE_HTML);
  }

  delay(1);
  client.stop();
}

void setup() {
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 3000) {}

  CMD_TOPIC    = String(TOPIC_BASE) + "/cmd";
  STATE_TOPIC  = String(TOPIC_BASE) + "/state";
  STATUS_TOPIC = String(TOPIC_BASE) + "/status";

  connectWiFi();
  connectMQTT();
  server.begin();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
  }
  if (!mqttClient.connected()) {
    connectMQTT();
  }
  mqttClient.loop();  // must be called regularly to process incoming messages / keepalive

  WiFiClient client = server.available();
  if (client) {
    handleClient(client);
  }
}
