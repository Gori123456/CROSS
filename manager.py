import json
import os
import time
import subprocess
import sys
import smtplib
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
import schedule
from PIL import ImageGrab  # pip install pillow

# --- LOGGING SETUP ---
def get_log_file_path():
    date_str = datetime.now().strftime("%Y-%m-%d")
    log_dir = os.path.join("scheduler_logs", date_str)
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, "scheduler_execution.log")

def log_message(message, level="INFO"):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted_msg = f"[{timestamp}] [{level}] {message}"
    print(formatted_msg)
    
    log_file = get_log_file_path()
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(formatted_msg + "\n")

# --- ALERTS & SCREENSHOTS ---
def send_failure_email(process_name, error_details, scheduler_path):
    log_message(f"🚨 Initiating failure email protocol for {process_name}...", "WARNING")
    
    screenshot_path = "failure_screenshot.png"
    try:
        screenshot = ImageGrab.grab()
        screenshot.save(screenshot_path)
        log_message("📸 Desktop screenshot captured successfully.", "INFO")
    except Exception as img_err:
        log_message(f"Failed to capture screenshot: {img_err}", "ERROR")
        screenshot_path = None

    try:
        with open(scheduler_path, 'r') as f:
            sched_config = json.load(f)
            
        action_json_path = sched_config["manager_config"]["action_json_path"]
        fallback_email = sched_config["manager_config"].get("global_alert_fallback", "")
        
        task_mail_config = {}
        for task in sched_config.get("schedules", []):
            if task.get("process_name") == process_name:
                task_mail_config = task.get("mail", {})
                break

        with open(action_json_path, 'r') as f:
            action_data = json.load(f)
        smtp_config = action_data.get("smtp_config", {})
        
        if not smtp_config:
            raise ValueError("Missing 'smtp_config' section in Action.json")
            
        from_email = smtp_config["username"]
        to_email = task_mail_config.get("to", fallback_email if fallback_email else from_email)
        cc_email = task_mail_config.get("cc", "")
        subject_title = task_mail_config.get("subject_prefix", f"CRITICAL FAILURE: {process_name}")

        msg = MIMEMultipart()
        msg["From"] = from_email
        msg["To"] = to_email
        if cc_email:
            msg["Cc"] = cc_email
        msg["Subject"] = f"{subject_title} - Run Failed After Retries"
        
        body = f"""
        <html>
        <body>
            <h2>Scheduler Manager Alert</h2>
            <p><strong>Triggered Process:</strong> {process_name}</p>
            <p><strong>Timestamp:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            <p><strong>Status:</strong> Failed after all retry attempts completed.</p>
            <hr/>
            <h3>Error Details / Stack Trace:</h3>
            <pre style="background-color: #f8f9fa; padding: 10px; border: 1px solid #dee2e6;">{error_details}</pre>
            <p>Check directory <code>scheduler_logs</code> for complete run execution logs.</p>
        </body>
        </html>
        """
        msg.attach(MIMEText(body, "html"))
        
        if screenshot_path and os.path.exists(screenshot_path):
            with open(screenshot_path, 'rb') as img_f:
                img_data = img_f.read()
            image_attachment = MIMEImage(img_data, name=os.path.basename(screenshot_path))
            msg.attach(image_attachment)

        log_message(f"Connecting to SMTP Server ({smtp_config['host']}:{smtp_config['port']})...", "INFO")
        server = smtplib.SMTP(smtp_config["host"], smtp_config["port"])
        if smtp_config.get("use_tls", True):
            server.starttls()
            
        server.login(smtp_config["username"], smtp_config["password"])
        recipients = [to_email] + ([cc_email] if cc_email else [])
        server.sendmail(from_email, recipients, msg.as_string())
        server.quit()
        
        log_message(f"✉️ Alert email successfully sent to {to_email}", "INFO")
        
        if screenshot_path and os.path.exists(screenshot_path):
            os.remove(screenshot_path)
            
    except Exception as mail_err:
        log_message(f"❌ Failed to dispatch failure email: {mail_err}", "CRITICAL")

# --- TASK ORCHESTRATION ---
def trigger_existing_script(process_name, scheduler_path):
    existing_script = "login_automation.py"
    
    try:
        with open(scheduler_path, 'r') as f:
            config = json.load(f)
        manager_cfg = config.get("manager_config", {})
        should_retry = manager_cfg.get("retry_on_failure", True)
        max_retries = manager_cfg.get("max_retries", 3) if should_retry else 1
        retry_delay_seconds = manager_cfg.get("retry_delay_minutes", 5) * 60
    except Exception as err:
        log_message(f"Error reading retry parameters, defaulting to 3 retries: {err}", "WARNING")
        max_retries = 3
        retry_delay_seconds = 300

    for attempt in range(1, max_retries + 1):
        log_message(f"🏃 [Attempt {attempt}/{max_retries}] Starting execution for {process_name}...")
        
        try:
            result = subprocess.run(
                [sys.executable, existing_script, process_name],
                capture_output=True,
                text=True,
                check=True
            )
            
            if result.stdout:
                log_message(f"Script output:\n{result.stdout.strip()}")
                
            log_message(f"✅ Success: {process_name} execution completed successfully on attempt {attempt}.", "INFO")
            return 
            
        except subprocess.CalledProcessError as e:
            error_summary = f"Exit code: {e.returncode}\nSTDOUT:\n{e.stdout}\nSTDERR:\n{e.stderr}"
            log_message(f"⚠️ Attempt {attempt} failed for {process_name}.", "WARNING")
            
            if attempt < max_retries:
                log_message(f"⏳ Waiting before next retry...", "INFO")
                time.sleep(retry_delay_seconds)
            else:
                log_message(f"❌ Critical: {process_name} failed all {max_retries} run attempts.", "CRITICAL")
                send_failure_email(process_name, error_summary, scheduler_path)

# --- INITIALIZATION ---
def initialize_scheduler():
    scheduler_path = os.path.join("activity", "scheduler.json")
    
    if not os.path.exists(scheduler_path):
        log_message(f"❌ Error: Cannot find scheduler file at {scheduler_path}", "CRITICAL")
        return

    try:
        with open(scheduler_path, 'r') as f:
            config = json.load(f)
    except Exception as e:
        log_message(f"❌ Error parsing json file: {e}", "CRITICAL")
        return
        
    log_message("Loaded scheduler configuration successfully.", "INFO")
    
    # Process tasks safely
    schedules = config.get("schedules", [])
    if not schedules:
        log_message("⚠️ Warning: No task blocks found inside 'schedules' array.", "WARNING")
        return

    for task in schedules:
        try:
            if not task.get("enabled", True):
                log_message(f"⏭️ Skipping disabled task: {task.get('process_name')}", "INFO")
                continue
                
            process = task.get("process_name")
            run_time = task.get("time")
            
            if not process or not run_time:
                log_message(f"⚠️ Skipping invalid task entry: {task}", "WARNING")
                continue

            # Hooking up explicitly to schedule library
            schedule.every().day.at(run_time).do(
                trigger_existing_script, 
                process_name=process, 
                scheduler_path=scheduler_path
            )
            log_message(f"📅 Successfully registered {process} to run daily at {run_time}", "INFO")
        except Exception as task_err:
            log_message(f"❌ Failed to register task entry: {task_err}", "ERROR")

if __name__ == "__main__":
    log_message("🤖 Manager daemon initializing...", "INFO")
    initialize_scheduler()
    log_message("🚀 Manager is running actively in the background. Monitoring schedules...", "INFO")
    
    while True:
        schedule.run_pending()
        time.sleep(1)