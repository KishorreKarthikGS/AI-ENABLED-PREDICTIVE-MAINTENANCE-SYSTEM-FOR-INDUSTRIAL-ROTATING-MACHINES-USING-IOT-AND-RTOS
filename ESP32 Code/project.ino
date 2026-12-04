#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_ADXL345_U.h>
#include <Adafruit_INA219.h>
#include <DHT.h>

//================ Pins & Actuators ==================
#define DHTPIN 4
#define DHTTYPE DHT11
#define BUZZER_PIN 26
#define RELAY_PIN 5 

int CRITICAL_COUNT = 0;
bool machineLocked = false;

DHT dht(DHTPIN, DHTTYPE);
Adafruit_ADXL345_Unified accel(12345);
Adafruit_INA219 ina219;

//================ WiFi & MQTT =====================
const char* ssid = "Abhishek";
const char* password = "abhishek";
const char* mqtt_server = "broker.hivemq.com";
const int mqtt_port = 1883;
const char* mqtt_topic = "machinehealth/esp32/data";

WiFiClient espClient;
PubSubClient client(espClient);

//================ IPC Handles =====================
QueueHandle_t sensorQueue;
QueueHandle_t mqttQueue;
QueueHandle_t debugQueue;
SemaphoreHandle_t dataReadySemaphore;
SemaphoreHandle_t machineMutex;

//================ Shared Struct ===================
struct SensorData {
  float vibration;
  float current_mA;
  float temperature;
};

//================ WiFi Setup ======================
void setupWiFi() {
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi connected");
  Serial.print("IP Address: ");
  Serial.println(WiFi.localIP());
}

//================ MQTT Callback ===================
void callback(char* topic, byte* payload, unsigned int length) {
  String messageTemp;
  for (int i = 0; i < length; i++) {
    messageTemp += (char)payload[i];
  }
  
  Serial.print("Message arrived on [");
  Serial.print(topic);
  Serial.print("]: ");
  Serial.println(messageTemp);

  if (String(topic) == "machine/control") {
    xSemaphoreTake(machineMutex, portMAX_DELAY);
    
    // 1. DASHBOARD RED BUTTON / AI AUTOMATIC LOCKOUT
    if (messageTemp == "STOP_MACHINE") {
      Serial.println("🚨 DASHBOARD COMMAND: STOP MACHINE RECEIVED!");
      machineLocked = true;
    } 
    // 2. DASHBOARD GREEN BUTTON RESET
    else if (messageTemp == "START_MACHINE") {
      Serial.println("🟢 DASHBOARD COMMAND: SYSTEM RESET RECEIVED!");
      machineLocked = false;
      CRITICAL_COUNT = 0; // Reset hardware trip counter
    }
    
    xSemaphoreGive(machineMutex);
  }
}

//================ MQTT Setup ======================
void reconnectMQTT() {
  while (!client.connected()) {
    Serial.print("Connecting to MQTT...");
    String clientId = "ESP32_IPC_" + String(random(0xffff), HEX);

    if (client.connect(clientId.c_str(), NULL, NULL, "machinehealth/status", 1, true, "ESP32 disconnected")) {
      Serial.println("Connected to broker");
      client.publish("machinehealth/status", "ESP32 connected", true);
      client.subscribe("machine/control"); // Listen for dashboard commands
    } else {
      Serial.print("Failed, state=");
      Serial.println(client.state());
      delay(2000);
    }
  }
}

//================ FreeRTOS Tasks ==================

// Task 1: Non-blocking Sensor Reading
void sensorTask(void* parameter) {
  SensorData data;
  for (;;) {
    sensors_event_t event;
    accel.getEvent(&event);
    float raw_vib = sqrt(event.acceleration.x * event.acceleration.x + 
                         event.acceleration.y * event.acceleration.y + 
                         event.acceleration.z * event.acceleration.z);
    data.vibration = abs(raw_vib - 9.81);

    data.current_mA = ina219.getCurrent_mA();
    float t = dht.readTemperature();
    data.temperature = isnan(t) ? 0 : t;

    // Non-blocking queue sends
    xQueueSend(sensorQueue, &data, 0);
    xQueueSend(mqttQueue, &data, 0);
    xQueueSend(debugQueue, &data, 0);

    // Signal healthTask that new data is ready
    xSemaphoreGive(dataReadySemaphore);

    vTaskDelay(1000 / portTICK_PERIOD_MS);
  }
}

// Task 2: Health Monitor & Actuator Safety Control
void healthTask(void* parameter) {
  SensorData received;
  for (;;) {
    if (xSemaphoreTake(dataReadySemaphore, portMAX_DELAY)) {
      if (xQueueReceive(sensorQueue, &received, 0)) {
        
        xSemaphoreTake(machineMutex, portMAX_DELAY);

        if (machineLocked) {
          // System Locked: Cut motor power and activate buzzer
          digitalWrite(RELAY_PIN, LOW);
          digitalWrite(BUZZER_PIN, HIGH);
        } 
        else if (received.vibration < 2.5 && received.current_mA < 600 && received.temperature < 38) {
          // Normal Operating Range: Ensure motor RUNS and buzzer is SILENT
          digitalWrite(BUZZER_PIN, LOW);
        } 
        else if (received.vibration < 4.3 && received.current_mA < 1200 && received.temperature < 45) {
          // Warning Range (Keep motor running, sound alert)
          digitalWrite(BUZZER_PIN, HIGH);
        } 
        else {
          // Critical Range
          CRITICAL_COUNT++;
          Serial.print("Critical Count: ");
          Serial.println(CRITICAL_COUNT);

          digitalWrite(BUZZER_PIN, HIGH);
          if (CRITICAL_COUNT >= 3) {
            machineLocked = true; // Auto-latch hardware stop
            digitalWrite(RELAY_PIN, LOW);
            Serial.println("***** CRITICAL TRIP: MACHINE STOPPED *****");
          }
        }

        xSemaphoreGive(machineMutex);
      }
    }
  }
}

// Task 3: MQTT Telemetry Transmission
void mqttTask(void* parameter) {
  SensorData received;
  for (;;) {
    if (!client.connected()) reconnectMQTT();
    client.loop();

    while (xQueueReceive(mqttQueue, &received, 0)) {
      xSemaphoreTake(machineMutex, portMAX_DELAY);
      bool isLocked = machineLocked;
      xSemaphoreGive(machineMutex);

      String payload = "{";
      payload += "\"time\":" + String(millis());
      payload += ",\"vibration\":" + String(received.vibration, 2);
      payload += ",\"current\":" + String(received.current_mA, 2);
      payload += ",\"temperature\":" + String(received.temperature, 2);
      payload += ",\"locked\":" + String(isLocked ? "true" : "false");
      payload += "}";

      client.publish(mqtt_topic, payload.c_str(), true);
    }
    vTaskDelay(1000 / portTICK_PERIOD_MS);
  }
}

// Task 4: Debug Printing
void debugTask(void* parameter) {
  SensorData received;
  for (;;) {
    while (xQueueReceive(debugQueue, &received, 0)) {
      xSemaphoreTake(machineMutex, portMAX_DELAY);
      bool lockedCopy = machineLocked;
      int criticalCopy = CRITICAL_COUNT;
      xSemaphoreGive(machineMutex);

      Serial.println("------------------------");
      Serial.print("Vibration : "); Serial.print(received.vibration); Serial.println(" g");
      Serial.print("Current   : "); Serial.print(received.current_mA); Serial.println(" mA");
      Serial.print("Temp      : "); Serial.print(received.temperature); Serial.println(" °C");
      Serial.print("Criticals : "); Serial.println(criticalCopy);
      Serial.print("Stopped   : "); Serial.println(lockedCopy ? "YES" : "NO");
      Serial.println("------------------------");
    }
    vTaskDelay(1000 / portTICK_PERIOD_MS);
  }
}

//================ Setup ===========================
void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(RELAY_PIN, OUTPUT);

  // Default state: Motor RUNNING, Buzzer SILENT
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(RELAY_PIN, HIGH);

  Wire.begin();
  dht.begin();
  accel.begin();
  accel.setRange(ADXL345_RANGE_16_G);
  ina219.begin();

  setupWiFi();
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);

  // Create IPC Objects
  sensorQueue = xQueueCreate(10, sizeof(SensorData));
  mqttQueue = xQueueCreate(10, sizeof(SensorData));
  debugQueue = xQueueCreate(10, sizeof(SensorData));
  dataReadySemaphore = xSemaphoreCreateBinary();
  machineMutex = xSemaphoreCreateMutex();

  // Create FreeRTOS Tasks
  xTaskCreate(sensorTask, "Sensor Task", 4096, NULL, 2, NULL);
  xTaskCreate(healthTask, "Health Task", 4096, NULL, 3, NULL);
  xTaskCreate(mqttTask,   "MQTT Task",   4096, NULL, 3, NULL);
  xTaskCreate(debugTask,  "Debug Task",  2048, NULL, 1, NULL);
}

void loop() {
  // Managed by FreeRTOS task scheduler
}