import streamlit as st
import json
import time
import base64
import platform
import os
import sqlite3
import hashlib
from datetime import datetime
from pathlib import Path
import plotly.graph_objects as go
import paho.mqtt.publish as publish
from ai_agent import run_ai_agent

# Backend Audio Override Imports
import pygame
from ctypes import cast, POINTER
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

# ==========================================
# 1. PAGE CONFIGURATION
# ==========================================
st.set_page_config(
    page_title="⚙️ Predictive-Maintenance Dashboard | Machine Health AI",
    page_icon="⚙️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==========================================
# 2. DATABASE & AUTHENTICATION SETUP
# ==========================================
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(CURRENT_DIR, "predictive_maintenance_users.db")       

def init_db():
    """Safely initialize the database, auto-deleting if corrupted, and ensure default admin exists."""
    if os.path.exists(DB_FILE):
        try:
            test_conn = sqlite3.connect(DB_FILE)
            test_conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
            test_conn.close()
        except sqlite3.DatabaseError:
            try:
                test_conn.close()
            except:
                pass
            os.remove(DB_FILE)
            print("🔄 Corrupted database detected and removed. Creating a fresh one.")

    conn = sqlite3.connect(DB_FILE, timeout=10)
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password TEXT)')
    
    # Ensure default 'admin' account exists with password 'admin123'
    c.execute('SELECT * FROM users WHERE username = ?', ('admin',))
    if not c.fetchone():
        default_admin_hash = hashlib.sha256(str.encode('admin123')).hexdigest()
        c.execute('INSERT INTO users (username, password) VALUES (?, ?)', ('admin', default_admin_hash))
    
    conn.commit()
    conn.close()

def hash_password(password):
    return hashlib.sha256(str.encode(password)).hexdigest()

def add_user(username, password):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    try:
        c.execute('INSERT INTO users (username, password) VALUES (?, ?)', (username, hash_password(password)))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    conn.close()
    return success

def login_user(username, password):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('SELECT * FROM users WHERE username = ? AND password = ?', (username, hash_password(password)))
    data = c.fetchall()
    conn.close()
    return data

def get_all_users():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('SELECT username FROM users')
    users = c.fetchall()
    conn.close()
    return [u[0] for u in users]

def delete_user(username):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('DELETE FROM users WHERE username = ?', (username,))
    conn.commit()
    conn.close()

def update_username(old_username, new_username):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    try:
        c.execute('UPDATE users SET username = ? WHERE username = ?', (new_username, old_username))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    conn.close()
    return success

def update_password(username, new_password):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('UPDATE users SET password = ? WHERE username = ?', (hash_password(new_password), username))
    conn.commit()
    conn.close()

init_db()

if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "username" not in st.session_state:
    st.session_state.username = ""

if "failed_attempts" not in st.session_state:
    st.session_state.failed_attempts = 0
if "lockout_time" not in st.session_state:
    st.session_state.lockout_time = 0

# ==========================================
# 3. CSS & HELPER FUNCTIONS
# ==========================================
st.markdown("""
<style>
    .stApp { background: #0F172A; color: #E2E8F0; }
    
    .panel-box {
        background: #1E293B; border: 1px solid #334155; border-radius: 8px; padding: 15px; 
        box-shadow: 0 4px 6px rgba(0, 0, 0, 0.3); margin-bottom: 15px;
    }
    
    .metric-card {
        background: #1E293B; border: 1px solid #334155; border-radius: 8px; padding: 15px; 
        display: flex; flex-direction: column; align-items: center; justify-content: center;
    }
    .metric-header { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; color: #94A3B8; font-size: 0.8rem; letter-spacing: 1px;}
    .metric-value { font-size: 2rem; font-weight: 700; color: #38BDF8; margin-bottom: 5px; text-align: center; }
    .metric-unit { font-size: 1rem; color: #94A3B8; }
    .metric-sub { font-size: 0.75rem; color: #10B981; text-align: center; }
    .metric-sub-alert { font-size: 0.75rem; color: #EF4444; text-align: center; }
    
    .alert-log-item { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #334155; font-size: 0.8rem;}
    .perf-bar-container { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; font-size: 0.85rem;}
    .perf-bar { height: 6px; background: #334155; border-radius: 3px; flex-grow: 1; margin: 0 15px; overflow: hidden; }
    .perf-fill { height: 100%; background: #10B981; }
</style>
""", unsafe_allow_html=True)

def send_mqtt_command(command):
    try:
        publish.single(topic="machine/control", payload=command, hostname="broker.hivemq.com")
        print(f"✅ LIVE MQTT COMMAND PUBLISHED: {command} to topic 'machine/control'")
    except Exception as e:
        print(f"❌ Failed to send MQTT command: {e}")

def override_system_audio():
    system_os = platform.system()
    original_volume, original_mute = None, None
    if system_os == "Windows":
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            original_mute = volume.GetMute()
            original_volume = volume.GetMasterVolumeLevelScalar()
            volume.SetMute(0, None)
            volume.SetMasterVolumeLevelScalar(1.0, None)
        except Exception: pass
    return original_volume, original_mute

def restore_system_audio(original_volume, original_mute):
    if platform.system() == "Windows" and original_volume is not None:
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(original_volume, None)
            volume.SetMute(original_mute, None)
        except Exception: pass

# ==========================================
# 4. DASHBOARD MEMORY (SESSION STATE)
# ==========================================
if "time_hist" not in st.session_state:
    st.session_state.time_hist = []
    st.session_state.temp_hist = []
    st.session_state.vib_hist = []
    st.session_state.curr_hist = []
    st.session_state.health_hist = []
    st.session_state.alert_log = []
    
    st.session_state.alarm_ringing = False
    st.session_state.orig_vol, st.session_state.orig_mute = None, None
    st.session_state.critical_count = 0
    st.session_state.machine_locked = False

# ==========================================
# 5. SECURE LOGIN / PROTECTED REGISTER ROUTER
# ==========================================
if not st.session_state.logged_in:
    col1, col2, col3 = st.columns([1, 1.5, 1])
    with col2:
        st.markdown("<div style='text-align: center; margin-bottom: 20px;'><h2>🔐 Secure Predictive-Maintenance Access</h2><p style='color: #94A3B8;'>Enterprise Telemetry Dashboard</p></div>", unsafe_allow_html=True)
        
        current_time = time.time()
        if st.session_state.lockout_time > current_time:
            remaining_lockout = int(st.session_state.lockout_time - current_time)
            st.error(f"🚨 SECURITY LOCKOUT: Too many incorrect login attempts. Please wait **{remaining_lockout} seconds** before trying again.")
            time.sleep(1)
            st.rerun()

        menu = ["Login", "Register New User (Requires Admin Permission)"]
        choice = st.selectbox("Action", menu)

        if choice == "Login":
            with st.form("login_form"):
                username = st.text_input("Username")
                password = st.text_input("Password", type="password")
                submit = st.form_submit_button("Secure Login", width='stretch')
                
                if submit:
                    if not username or not password:
                        st.warning("⚠️ Please fill in both fields.")
                    else:
                        result = login_user(username, password)
                        if result:
                            st.session_state.failed_attempts = 0
                            st.session_state.logged_in = True
                            st.session_state.username = username
                            st.rerun()
                        else:
                            st.session_state.failed_attempts += 1
                            remaining_tries = 3 - st.session_state.failed_attempts
                            
                            if st.session_state.failed_attempts >= 3:
                                st.session_state.lockout_time = time.time() + 30
                                st.error("🚨 Maximum failed login attempts reached! Locked out for 30 seconds.")
                                time.sleep(1)
                                st.rerun()
                            else:
                                st.error(f"❌ Incorrect Username or Password. Warning: {remaining_tries} attempt(s) remaining before security lockout.")

        elif choice == "Register New User (Requires Admin Permission)":
            with st.form("register_form"):
                st.markdown("<p style='color: #38BDF8; font-size: 0.85rem;'>ℹ️ New registrations require administrator approval/password.</p>", unsafe_allow_html=True)
                new_user = st.text_input("New Username")
                new_password = st.text_input("New Password", type="password")
                confirm_password = st.text_input("Confirm Password", type="password")
                admin_pass_input = st.text_input("Admin Password (Required for Authorization)", type="password")
                submit = st.form_submit_button("Request Admin Approval & Register", width='stretch')
                
                if submit:
                    if not new_user or not new_password or not confirm_password or not admin_pass_input:
                        st.warning("⚠️ Please fill out all fields including the Admin Password.")
                    elif len(new_password) < 6:
                        st.warning("⚠️ Security Policy: Password must be at least 6 characters long.")
                    elif new_password != confirm_password:
                        st.error("❌ Passwords do not match.")
                    else:
                        admin_check = login_user("admin", admin_pass_input)
                        if not admin_check:
                            st.error("🚨 Authorization Failed: Incorrect Admin Password! Registration denied.")
                        else:
                            success = add_user(new_user, new_password)
                            if success:
                                st.success(f"✅ Admin approved! Secure account created for '{new_user}'. You can now login freely.")
                            else:
                                st.error("⚠️ Username already exists.")
    st.stop()

# ==========================================
# 6. SIDEBAR SETUP & NAVIGATION ROUTER
# ==========================================
BASE_DIR = Path(__file__).resolve().parent
json_path = BASE_DIR / "sensor_data.json" if (BASE_DIR / "sensor_data.json").exists() else BASE_DIR.parent / "sensor_data.json"
audio_path = BASE_DIR / "alarm1.mp3" 

if "audio_base64" not in st.session_state:
    if audio_path.exists():
        with open(audio_path, "rb") as audio_file:
            st.session_state.audio_base64 = f"data:audio/mpeg;base64,{base64.b64encode(audio_file.read()).decode()}"
    else:
        st.session_state.audio_base64 = None

if st.session_state.audio_base64:
    st.markdown(f'<audio id="hiddenAudioData" src="{st.session_state.audio_base64}" style="display:none;"></audio>', unsafe_allow_html=True)

is_hardware_online = False
file_update_str = "No Data Yet"
if json_path.exists():
    file_mod_time = os.path.getmtime(json_path)
    current_time_epoch = time.time()
    file_update_str = datetime.fromtimestamp(file_mod_time).strftime('%d %b %Y | %I:%M:%S %p')
    if (current_time_epoch - file_mod_time) < 6.0:
        is_hardware_online = True

with st.sidebar:
    st.markdown("### 📊 NAVIGATION")
    nav_selection = st.radio("Navigation Menu", ["Dashboard", "System Overview", "Live Data", "Historical Data", "Registered Users", "AI Prediction", "Alerts", "Settings"], label_visibility="collapsed")
    st.markdown("---")
    
    st.markdown(f"👤 **Operator:** `{st.session_state.username}`")
    st.markdown("<br>", unsafe_allow_html=True)
    
    status_html = "<span style='color:#10B981; font-weight:bold;'>🟢 ONLINE</span>" if is_hardware_online else "<span style='color:#EF4444; font-weight:bold;'>🔴 OFFLINE</span>"

    st.markdown(f"""
    <div class='panel-box'>
        <b>SYSTEM STATUS</b><br>
        {status_html}<br><br>
        <span style='font-size:0.75rem;color:#94A3B8;'>Last Updated:<br>{file_update_str}</span>
    </div>
    """, unsafe_allow_html=True)
    
    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("🚪 Secure Logout", width='stretch'):
        st.session_state.logged_in = False
        st.session_state.username = ""
        st.rerun()

# ==========================================
# 7. MULTI-PAGE ROUTING LOGIC
# ==========================================
if nav_selection == "System Overview":
    st.markdown("## 🖥️ System Overview & Architecture")
    st.markdown("---")
    st.markdown("""
    <div class='panel-box'>
        <h4>Predictive-Maintenance Automation Pipeline</h4>
        <p>This system integrates edge computing devices (ESP32 microcontrollers) with cloud MQTT brokers and local AI inference engines to provide continuous predictive maintenance.</p>
        <ul>
            <li><b>Microcontroller:</b> ESP32 NodeMCU executing FreeRTOS multi-threading tasks.</li>
            <li><b>Sensors:</b> ADXL345 (Vibration), INA219 (Current/Power), DHT11 (Temperature).</li>
            <li><b>Communication:</b> PubSubClient MQTT over HiveMQ cloud broker.</li>
            <li><b>Actuator:</b> 1-Channel Relay Module for automated emergency lockdown protection.</li>
        </ul>
    </div>
    """, unsafe_allow_html=True)
    st.stop()

elif nav_selection == "Live Data":
    st.markdown("## 📡 Live Raw Telemetry Stream")
    st.markdown("---")
    try:
        with open(json_path, "r") as f:
            raw_data = json.load(f)
        st.json(raw_data)
    except Exception as e:
        st.warning(f"Waiting for telemetry payload: {e}")
    st.stop()

elif nav_selection == "Historical Data":
    st.markdown("## 📈 Historical Sensor Logs")
    st.markdown("---")
    if len(st.session_state.time_hist) > 0:
        import pandas as pd
        df_hist = pd.DataFrame({
            "Time": st.session_state.time_hist,
            "Temperature (°C)": st.session_state.temp_hist,
            "Vibration (g)": st.session_state.vib_hist,
            "Current (A)": st.session_state.curr_hist,
            "Health Score": st.session_state.health_hist
        })
        st.dataframe(df_hist, width='stretch')
    else:
        st.info("No historical logs captured yet during this session.")
    st.stop()

elif nav_selection == "Registered Users":
    st.markdown("## 👥 Registered System Users & Management")
    st.markdown("---")
    
    registered_users = get_all_users()
    total_users = len(registered_users)
    
    st.markdown(f"""
    <div class='panel-box'>
        <h4>User Database Summary</h4>
        <p style='font-size: 1.2rem; color: #38BDF8;'><b>Total Registered Users:</b> {total_users}</p>
    </div>
    """, unsafe_allow_html=True)
    
    if total_users > 0:
        import pandas as pd
        df_users = pd.DataFrame({
            "ID": range(1, total_users + 1),
            "Username": registered_users
        })
        st.dataframe(df_users, width='stretch', hide_index=True)
        
        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown("### ⚙️ Individual User Options & Actions")
        st.markdown("<p style='color: #94A3B8; font-size: 0.85rem;'>Click on any user below to open their management and security settings.</p>", unsafe_allow_html=True)
        
        for idx, u in enumerate(registered_users):
            with st.expander(f"👤 Manage User: {u} (ID: {idx + 1})"):
                col_e1, col_e2 = st.columns(2)
                
                with col_e1:
                    st.markdown("#### ✏️ Edit Details")
                    with st.form(key=f"edit_form_{u}"):
                        new_name_input = st.text_input("New Username", value=u)
                        old_pass_input = st.text_input("Old Password (Required for Password Change)", type="password", key=f"old_p_{u}")
                        new_pass_input = st.text_input("New Password (Leave blank to keep current)", type="password", key=f"new_p_{u}")
                        submit_edit = st.form_submit_button("Update Account", width='stretch')
                        
                        if submit_edit:
                            verify_old = login_user(u, old_pass_input)
                            if not verify_old:
                                st.error("❌ Authentication Failed: Incorrect Old Password.")
                            else:
                                if new_name_input != u:
                                    name_success = update_username(u, new_name_input)
                                    if not name_success:
                                        st.error("⚠️ Username already taken.")
                                        st.stop()
                                    else:
                                        if st.session_state.username == u:
                                            st.session_state.username = new_name_input
                                        u = new_name_input

                                if new_pass_input:
                                    if len(new_pass_input) < 6:
                                        st.warning("⚠️ Password must be at least 6 characters.")
                                        st.stop()
                                    else:
                                        update_password(u, new_pass_input)

                                st.success("✅ Account updated successfully!")
                                time.sleep(1)
                                st.rerun()

                with col_e2:
                    st.markdown("#### 🗑️ Remove User")
                    with st.form(key=f"del_form_{u}"):
                        admin_confirm_password = st.text_input("Enter Admin Password to Authorize", type="password", key=f"del_p_{u}")
                        submit_delete = st.form_submit_button("⚠️ Delete User", type="primary", width='stretch')
                        
                        if submit_delete:
                            admin_check = login_user("admin", admin_confirm_password)
                            if not admin_check:
                                st.error("❌ Deletion Denied: Incorrect Admin Password.")
                            else:
                                is_deleting_self = (u == st.session_state.username)
                                delete_user(u)
                                
                                if is_deleting_self:
                                    st.success("✅ Account deleted. Switching to admin session...")
                                    st.session_state.username = "admin"
                                    time.sleep(1.5)
                                    st.rerun()
                                else:
                                    st.success(f"✅ User '{u}' deleted successfully.")
                                    time.sleep(1)
                                    st.rerun()
    else:
        st.info("No registered users found in database.")
    st.stop()

elif nav_selection == "AI Prediction":
    st.markdown("## 🧠 AI Diagnostic Intelligence")
    st.markdown("---")
    try:
        with open(json_path, "r") as f:
            latest_json = f.read()
        ai_raw = run_ai_agent(latest_json)
        ai_parsed = json.loads(ai_raw)
        st.markdown(f"""
        <div class='panel-box'>
            <h4>Latest Machine Inference Model Output</h4>
            <p><b>Status:</b> {ai_parsed.get('status')}</p>
            <p><b>Identified Condition:</b> {ai_parsed.get('fault')}</p>
            <p><b>Health Score:</b> {ai_parsed.get('health_score')}%</p>
        </div>
        """, unsafe_allow_html=True)
    except Exception as e:
        st.error(f"Could not fetch AI diagnostics: {e}")
    st.stop()

elif nav_selection == "Alerts":
    st.markdown("## 🚨 System Alert History")
    st.markdown("---")
    if len(st.session_state.alert_log) == 0:
        st.success("✅ No critical alerts recorded during this session.")
    else:
        for alert in st.session_state.alert_log:
            st.markdown(f"<div class='panel-box'>{alert}</div>", unsafe_allow_html=True)
    st.stop()

elif nav_selection == "Settings":
    st.markdown("## ⚙️ System Configuration & Thresholds")
    st.markdown("---")
    st.markdown("""
    <div class='panel-box'>
        <h4>Safety Limit Thresholds</h4>
        <p><b>Max Temperature Limit:</b> 60.0 °C</p>
        <p><b>Max Vibration Limit:</b> 4.5 g</p>
        <p><b>Max Current Limit:</b> 2.0 A</p>
        <p><b>MQTT Broker Host:</b> broker.hivemq.com (Port 1883)</p>
    </div>
    """, unsafe_allow_html=True)
    st.stop()


# ==========================================
# 8. MAIN DASHBOARD VIEW (Default View)
# ==========================================
try:
    with open(json_path, "r") as f:
        sensor_data = json.loads(f.read())
    ai_output = json.loads(run_ai_agent(json.dumps(sensor_data)))

    status = ai_output.get("status", "Unknown")
    fault = ai_output.get("fault", "None")
    health_score = ai_output.get("health_score", 0)

    # --- MEMORY LOGGING ---
    curr_time = datetime.now().strftime('%H:%M:%S')
    
    # Avoid duplicate timestamps if telemetry updates happen within the same second
    if len(st.session_state.time_hist) == 0 or st.session_state.time_hist[-1] != curr_time:
        st.session_state.time_hist.append(curr_time)
        st.session_state.temp_hist.append(sensor_data.get("temperature", 0.0))
        st.session_state.vib_hist.append(sensor_data.get("vibration", 0.0))
        st.session_state.curr_hist.append(sensor_data.get("current", 0.0))
        st.session_state.health_hist.append(health_score)
        
        if len(st.session_state.time_hist) > 30:
            st.session_state.time_hist.pop(0)
            st.session_state.temp_hist.pop(0)
            st.session_state.vib_hist.pop(0)
            st.session_state.curr_hist.pop(0)
            st.session_state.health_hist.pop(0)

    if status != "Normal":
        new_alert = f"🚨 {status}: {fault} - {curr_time}"
        if len(st.session_state.alert_log) == 0 or st.session_state.alert_log[0] != new_alert:
            st.session_state.alert_log.insert(0, new_alert)
            if len(st.session_state.alert_log) > 4:
                st.session_state.alert_log.pop()

    # --- STABILIZED STATE MACHINE (PREVENTS FLICKERING/CHATTERING) ---
    recovery_triggered_this_cycle = False
    
    if status != "Normal":
        st.session_state.critical_count += 1
        
        if not st.session_state.alarm_ringing:
            vol, mute = override_system_audio()
            st.session_state.orig_vol, st.session_state.orig_mute = vol, mute
            if audio_path.exists():
                try:
                    if not pygame.mixer.get_init(): pygame.mixer.init()
                    pygame.mixer.music.load(str(audio_path))
                    pygame.mixer.music.play(-1)
                except Exception: pass
            st.session_state.alarm_ringing = True
            
        st.markdown("""<script>if (window.top.customSiren && window.top.customSiren.paused) { window.top.customSiren.play(); }</script>""", unsafe_allow_html=True)

        # Only send STOP_MACHINE if the machine isn't already locked (prevents spamming MQTT)
        if st.session_state.critical_count >= 2 and not st.session_state.machine_locked:
            send_mqtt_command("STOP_MACHINE")
            st.session_state.machine_locked = True
            
    else:
        st.session_state.critical_count = 0
        
        # Only send START_MACHINE if the machine was actually locked before (prevents continuous loop spam)
        if st.session_state.machine_locked:
            send_mqtt_command("START_MACHINE")
            st.session_state.machine_locked = False 
            recovery_triggered_this_cycle = True

        if st.session_state.alarm_ringing:
            try:
                if pygame.mixer.get_init(): pygame.mixer.music.stop()
            except Exception: pass
            restore_system_audio(st.session_state.orig_vol, st.session_state.orig_mute)
            st.session_state.alarm_ringing = False
            
        st.markdown("""<script>if (window.top.customSiren && !window.top.customSiren.paused) { window.top.customSiren.pause(); window.top.customSiren.currentTime = 0; }</script>""", unsafe_allow_html=True)

    # --- HEADER ---
    motor_path = BASE_DIR / "motor.png"
    if motor_path.exists():
        with open(motor_path, "rb") as img_file:
            motor_b64 = base64.b64encode(img_file.read()).decode()
            motor_html = f'<img src="data:image/png;base64,{motor_b64}" style="width: 90px; height: auto; object-fit: contain;">'
    else:
        motor_html = '<div style="width: 80px; height: 60px; background: #334155; border-radius: 8px; display:flex; align-items:center; justify-content:center;">⚙️</div>'

    badge_bg = "rgba(16, 185, 129, 0.1)" if status == "Normal" else "rgba(239, 68, 68, 0.1)"
    badge_border = "#10B981" if status == "Normal" else "#EF4444"
    badge_icon = "✅" if status == "Normal" else "🚨"

    st.markdown(f"""
    <div class="panel-box" style="display:flex; justify-content:space-between; align-items:center;">
        <div style="display:flex; align-items:center; gap: 15px;">
            {motor_html}
            <div>
                <h3 style="margin:0;">AI-ENABLED PREDICTIVE MAINTENANCE</h3>
                <p style="margin:0; color:#94A3B8;">Real-time Monitoring of Industrial Rotating Machines</p>
            </div>
        </div>
        <div style="border: 1px solid {badge_border}; padding: 10px 20px; border-radius: 8px; text-align:center; background: {badge_bg};">
            <div style="font-size:0.75rem; color:#94A3B8;">HEALTH STATUS</div>
            <div style="color:{badge_border}; font-weight:bold; font-size:1.2rem;">{badge_icon} {status.upper()}</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    if st.session_state.machine_locked:
        st.error("🤖 SYSTEM AUTO-SHUTDOWN: Critical threshold breached. Machine locked via AI.")
    if recovery_triggered_this_cycle:
        st.success("✅ AI RECOVERY: Sensors returned to normal. Machine auto-restarted instantly!")

    # --- TOP 4 METRICS ---
    c_temp, c_vib, c_curr, c_hlth = st.columns(4)
    t_val, v_val, c_val = st.session_state.temp_hist[-1], st.session_state.vib_hist[-1], st.session_state.curr_hist[-1]
    
    t_class = "metric-sub" if t_val < 60 else "metric-sub-alert"
    v_class = "metric-sub" if v_val < 4.5 else "metric-sub-alert"
    c_class = "metric-sub" if c_val < 2.0 else "metric-sub-alert"
    h_class = "metric-sub" if status == "Normal" else "metric-sub-alert"
    h_color = "#E2E8F0" if status == "Normal" else "#EF4444"

    with c_temp: st.markdown(f"<div class='metric-card'><div class='metric-header'>🌡️ TEMPERATURE</div><div class='metric-value' style='color:#F87171;'>{t_val:.1f} <span class='metric-unit'>°C</span></div><div class='{t_class}'>Normal Range: &lt; 60 °C</div></div>", unsafe_allow_html=True)
    with c_vib: st.markdown(f"<div class='metric-card'><div class='metric-header'>〽️ VIBRATION (RMS)</div><div class='metric-value' style='color:#FBBF24;'>{v_val:.2f} <span class='metric-unit'>mm/s</span></div><div class='{v_class}'>Normal Range: &lt; 4.5 mm/s</div></div>", unsafe_allow_html=True)
    with c_curr: st.markdown(f"<div class='metric-card'><div class='metric-header'>⚡ CURRENT</div><div class='metric-value' style='color:#34D399;'>{c_val:.2f} <span class='metric-unit'>A</span></div><div class='{c_class}'>Normal Range: &lt; 2.0 A</div></div>", unsafe_allow_html=True)
    with c_hlth: st.markdown(f"<div class='metric-card'><div class='metric-header'>💖 HEALTH SCORE</div><div class='metric-value' style='color:{h_color};'>{health_score} <span class='metric-unit'>/ 100</span></div><div class='{h_class}'>{fault}</div></div>", unsafe_allow_html=True)

    # --- MIDDLE CHARTS ---
    col_line, col_gauge = st.columns([2.2, 1])
    
    with col_line:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=st.session_state.time_hist, y=st.session_state.temp_hist, mode='lines+markers', name='Temperature (°C)', line=dict(color='#F87171')))
        fig.add_trace(go.Scatter(x=st.session_state.time_hist, y=st.session_state.vib_hist, mode='lines+markers', name='Vibration (g)', line=dict(color='#FBBF24')))
        fig.add_trace(go.Scatter(x=st.session_state.time_hist, y=st.session_state.curr_hist, mode='lines+markers', name='Current (A)', line=dict(color='#34D399')))
        
        fig.update_layout(
            title=dict(text="REAL-TIME SENSOR DATA", font=dict(color='#94A3B8', size=14)),
            paper_bgcolor='#1E293B', plot_bgcolor='#1E293B', font=dict(color='#94A3B8'), 
            margin=dict(l=20, r=20, t=50, b=20), height=320, 
            xaxis=dict(showgrid=False), yaxis=dict(showgrid=True, gridcolor='#334155'), 
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
        )
        st.plotly_chart(fig, width='stretch', config={"displayModeBar": False})
        
    with col_gauge:
        gauge_color = "#10B981" if health_score >= 80 else ("#F59E0B" if health_score >= 50 else "#EF4444")
        fig_g = go.Figure(go.Indicator(
            mode="gauge+number", value=health_score,
            number={"font": {"size": 40, "color": "#E2E8F0"}, "suffix": "%"},
            gauge={
                "axis": {"range": [0, 100], "visible": False},
                "bar": {"color": gauge_color, "thickness": 0.2},
                "bgcolor": "#334155",
            }
        ))
        fig_g.update_layout(
            title=dict(text="PREDICTION RESULT", font=dict(color='#94A3B8', size=14)),
            paper_bgcolor='#1E293B', margin=dict(l=20, r=20, t=50, b=20), height=270
        )
        st.plotly_chart(fig_g, width='stretch', config={"displayModeBar": False})
        
        if status == "Normal":
            st.markdown("<div style='background: #1E293B; padding: 10px; border-radius: 5px; text-align:center; color:#10B981; font-size:0.85rem; margin-top:-20px;'>✅ The machine is operating normally.</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div style='background: #1E293B; padding: 10px; border-radius: 5px; text-align:center; color:#EF4444; font-size:0.85rem; margin-top:-20px;'>⚠️ {fault}</div>", unsafe_allow_html=True)

    # --- BOTTOM 3 PANELS ---
    bp1, bp2, bp3 = st.columns(3)
    
    with bp1:
        fig_h = go.Figure(go.Scatter(x=st.session_state.time_hist, y=st.session_state.health_hist, mode='lines+markers', line=dict(color='#38BDF8')))
        fig_h.update_layout(
            title=dict(text="HEALTH STATUS OVER TIME", font=dict(color='#94A3B8', size=14)),
            paper_bgcolor='#1E293B', plot_bgcolor='#1E293B', font=dict(color='#94A3B8'), 
            margin=dict(l=20, r=20, t=50, b=20), height=250, 
            xaxis=dict(showgrid=False), yaxis=dict(showgrid=True, gridcolor='#334155', range=[0, 100])
        )
        st.plotly_chart(fig_h, width='stretch', config={"displayModeBar": False})

    with bp2:
        alerts_html = "<div class='panel-box' style='height: 250px; overflow-y: auto;'><h6 style='color:#94A3B8; margin-top:0; margin-bottom:15px;'>RECENT ALERTS</h6>"
        if len(st.session_state.alert_log) == 0:
            alerts_html += "<div style='color:#10B981; margin-top:10px;'>✅ System Normal - No recent alerts.</div>"
        else:
            for alert in st.session_state.alert_log:
                alerts_html += f"<div class='alert-log-item'>{alert}</div>"
        alerts_html += "</div>"
        st.markdown(alerts_html, unsafe_allow_html=True)

    with bp3:
        perf_html = """
        <div class='panel-box' style='height: 250px;'>
            <h6 style='color:#94A3B8; margin-top:0; margin-bottom:15px;'>MODEL PERFORMANCE</h6>
            <div class='perf-bar-container'><span>Accuracy</span><div class='perf-bar'><div class='perf-fill' style='width: 92.4%;'></div></div><span>92.4%</span></div>
            <div class='perf-bar-container'><span>Precision</span><div class='perf-bar'><div class='perf-fill' style='width: 91.1%;'></div></div><span>91.1%</span></div>
            <div class='perf-bar-container'><span>Recall</span><div class='perf-bar'><div class='perf-fill' style='width: 90.3%;'></div></div><span>90.3%</span></div>
            <div class='perf-bar-container'><span>F1-Score</span><div class='perf-bar'><div class='perf-fill' style='width: 91.2%;'></div></div><span>91.2%</span></div>
        </div>
        """
        st.markdown(perf_html, unsafe_allow_html=True)

    # --- MANUAL MACHINE CONTROL PANEL ---
    st.markdown("---")
    mc1, mc2, mc3 = st.columns([1, 2, 1])
    with mc2:
        c_stop, c_reset = st.columns(2)
        with c_stop:
            if st.button("🚨 EMERGENCY STOP", type="primary", width='stretch'):
                send_mqtt_command("STOP_MACHINE")
                st.session_state.machine_locked = True
                st.error("🛑 MANUAL OVERRIDE: STOP COMMAND SENT!")
                time.sleep(1)
                st.rerun()
                
        with c_reset:
            if st.button("🟢 SYSTEM RESET", type="secondary", width='stretch'):
                send_mqtt_command("START_MACHINE")
                st.session_state.critical_count = 0
                st.session_state.machine_locked = False
                st.success("✅ SYSTEM RESET: START COMMAND SENT!")
                time.sleep(1)
                st.rerun()

except Exception as e: st.error(f"Error: {e}")

# Controlled smooth polling buffer (1 second) to eliminate flickering/chattering loops
time.sleep(1)
st.rerun()