import json
import paho.mqtt.client as mqtt

# MQTT Configuration (Must match your ESP32 exactly)
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
MQTT_TOPIC = "machinehealth/esp32/data"
FILE_NAME = "sensor_data.json"

# Callback: What happens when the ESP32 sends a message
def on_message(client, userdata, msg):
    try:
        # 1. Read the raw data sent by the ESP32
        payload = msg.payload.decode('utf-8')
        sensor_data = json.loads(payload)
        
        # 2. Inject a placeholder status for your dashboard (since we removed it from ESP32)
        sensor_data
        
        # 3. Overwrite the JSON file with the newest reading
        with open(FILE_NAME, "w") as f:
            json.dump(sensor_data, f, indent=4)
            
        print(f"Live Update: {sensor_data}")
        
    except Exception as e:
        print(f"Error saving data: {e}")

# Callback: Confirm successful connection
def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print(f"Connected to HiveMQ! Listening for ESP32 on topic: '{MQTT_TOPIC}'...")
        client.subscribe(MQTT_TOPIC)
    else:
        print(f"Failed to connect. Code: {reason_code}")

# Setup the MQTT Client
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

print("Starting Python Bridge. Press Ctrl+C to stop.")

# Connect and keep listening forever
client.connect(MQTT_BROKER, MQTT_PORT, 60)

try:
    client.loop_forever()
except KeyboardInterrupt:
    print("\nBridge stopped by user.")
    client.disconnect()