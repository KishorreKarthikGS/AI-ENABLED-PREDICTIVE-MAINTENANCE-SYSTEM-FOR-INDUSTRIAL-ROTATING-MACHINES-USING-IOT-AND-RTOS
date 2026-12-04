import json
import joblib
import pandas as pd
import warnings

print("Loading AI Model into RAM (This only happens ONCE!)...")
try:
    # We load the model outside the function so it stays in memory forever
    model = joblib.load("machine_health_model.pkl")
    if hasattr(model, "feature_names_in_"):
        feature_names = list(model.feature_names_in_)
    else:
        feature_names = ['vibration', 'current', 'temperature']
except FileNotFoundError:
    model = None
    feature_names = ['vibration', 'current', 'temperature']


# ====================================================
# 🚨 HARDWARE THRESHOLDS (Syncs exactly with Arduino)
# ====================================================
# Level 1: Warning (Buzzer ON)
WARN_VIB = 2.0
WARN_CUR = 800.0   # mA
WARN_TEMP = 40.0   # °C

# Level 2: Critical (Buzzer ON + Relay Cutoff)
CRIT_VIB = 5.0
CRIT_CUR = 1500.0  # mA
CRIT_TEMP = 50.0   # °C
# ====================================================


def run_ai_agent(sensor_json_string):
    # If the model didn't load, stop here
    if model is None:
        return json.dumps({"error": "Model file not found. Run train_model.py first."})

    # 1. Parse incoming JSON
    try:
        data = json.loads(sensor_json_string)
    except json.JSONDecodeError:
        return json.dumps({"error": "Invalid JSON format provided."})

    # 2. Extract features
    vibration = data.get("vibration", 0.0)
    current = data.get("current", 0.0)
    temperature = data.get("temperature", 0.0)

    # 3. Create DataFrame 
    df_features = pd.DataFrame([[vibration, current, temperature]], columns=feature_names)

    # 4. Predict using the RAM-cached model
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        prediction = model.predict(df_features)[0]

        # Calculate dynamic health score
        health_score = 95
        if hasattr(model, "predict_proba"):
            probs = model.predict_proba(df_features)[0]
            healthy_index = list(model.classes_).index("Healthy") if "Healthy" in model.classes_ else 0
            health_score = int(round(probs[healthy_index] * 100))

    # 5. ML Format Result
    if str(prediction).strip().lower() in ["healthy", "normal", "0"]:
        status = "Normal"
        fault = "None"
    else:
        status = "Warning"
        fault = str(prediction)

    # ====================================================
    # 6. HARDWARE SAFETY OVERRIDE
    # If the raw data crosses the Arduino limits, override
    # the ML model so the dashboard matches the buzzer!
    # ====================================================
    
    # Check CRITICAL State first (Relay Cutoff)
    if vibration >= CRIT_VIB or current >= CRIT_CUR or temperature >= CRIT_TEMP:
        status = "Critical Alert (Machine Cutoff)"
        faults = []
        if vibration >= CRIT_VIB: faults.append(f"Extreme Vib ({vibration}g)")
        if current >= CRIT_CUR: faults.append(f"Extreme Current ({current}mA)")
        if temperature >= CRIT_TEMP: faults.append(f"Extreme Temp ({temperature}°C)")
        
        fault = " & ".join(faults)
        if health_score > 20: health_score = 15  # Force gauge to deep red

    # Check WARNING State next (Buzzer Beeping)
    elif vibration >= WARN_VIB or current >= WARN_CUR or temperature >= WARN_TEMP:
        status = "Hardware Warning"
        faults = []
        if vibration >= WARN_VIB: faults.append(f"High Vib ({vibration}g)")
        if current >= WARN_CUR: faults.append(f"High Current ({current}mA)")
        if temperature >= WARN_TEMP: faults.append(f"High Temp ({temperature}°C)")
        
        fault = " & ".join(faults)
        if health_score > 60: health_score = 45  # Force gauge to yellow/red

    result = {
        "status": status,
        "fault": fault,
        "health_score": health_score
    }

    return json.dumps(result, indent=2)