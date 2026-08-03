import json
import os
import time
import subprocess
import sys
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
import schedule
from PIL import ImageGrab

# --- FORCE UTF-8 STDOUT/STDERR ENCODING FOR WINDOWS CONSOLE & EXE RUNTIMES ---
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# --- DIRECTORY STRUCTURE RESOLUTION ---
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SCHEDULER_PATH = os.path.join(BASE_DIR, "scheduler.json")
ACTIVITY_DIR = os.path.join(BASE_DIR, "activity")
SCHEDULER_LOGS_DIR = os.path.join(ACTIVITY_DIR, "scheduler_logs")

# --- LOGGING & MONITORING SETUP ---
def get_log_file_path():
    date_str = datetime.now().strftime("%Y-%m-%d")
    log_dir = os.path.join(SCHEDULER_LOGS_DIR, date_str)
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, "scheduler_execution.log")

def log_message(message, level="INFO"):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted_msg = f"[{timestamp}] [{level}] {message}"
    
    # Safe console printing fallback for non-UTF8 terminals
    try:
        print(formatted_msg)
    except UnicodeEncodeError:
        print(formatted_msg.encode('ascii', 'ignore').decode('ascii'))
    
    log_file = get_log_file_path()
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(formatted_msg + "\n")

def write_summary_log(process_name, status_result):
    try:
        os.makedirs(SCHEDULER_LOGS_DIR, exist_ok=True)
        summary_file_path = os.path.join(SCHEDULER_LOGS_DIR, "summary.json")

        now = datetime.now()
        new_entry = {
            "date": now.strftime("%d-%b-%Y"),
            "task": process_name,
            "Status": "success" if str(status_result).lower() == "success" else "unsuccess",
            "time": now.strftime("%H:%M:%S")
        }

        historical_records = []
        if os.path.exists(summary_file_path):
            try:
                with open(summary_file_path, "r", encoding="utf-8") as rf:
                    historical_records = json.load(rf)
                    if not isinstance(historical_records, list):
                        historical_records = []
            except Exception:
                historical_records = []

        historical_records.append(new_entry)

        with open(summary_file_path, "w", encoding="utf-8") as wf:
            json.dump(historical_records, wf, indent=2)

        log_message(f"✓ Summary log recorded safely in {summary_file_path}", "INFO")
    except Exception as summary_err:
        log_message(f"⚠️ Failed to write summary log entry: {summary_err}", "ERROR")

def send_to_cross_console(status_data):
    log_message(f"📡 Forwarding status to Cross-Console: {json.dumps(status_data)}", "INFO")

def parse_relative_date(date_token, date_format="%d%m%Y"):
    date_token = str(date_token).strip().lower()
    target_date = datetime.now()
    
    if date_token.startswith("t"):
        modifier = date_token[1:]
        if modifier:
            try:
                days_offset = int(modifier)
                target_date += timedelta(days=days_offset)
            except ValueError:
                pass
        return target_date.strftime(date_format)
    return date_token

def resolve_action_json_path(action_path_configured):
    if action_path_configured and os.path.exists(action_path_configured):
        return action_path_configured
    
    candidate_1 = os.path.join(ACTIVITY_DIR, "Action.json")
    if os.path.exists(candidate_1):
        return candidate_1

    candidate_2 = os.path.join(ACTIVITY_DIR, "activity.json")
    if os.path.exists(candidate_2):
        return candidate_2

    return os.path.join(BASE_DIR, "Action.json")

def send_custom_alert_email(process_name, subject, body_html, scheduler_path):
    try:
        with open(scheduler_path, 'r', encoding='utf-8') as f:
            sched_config = json.load(f)
            
        manager_cfg = sched_config.get("manager_config", {})
        configured_action_path = manager_cfg.get("action_json_path")
        action_json_path = resolve_action_json_path(configured_action_path)
        fallback_email = manager_cfg.get("global_alert_fallback", "")
        
        task_mail_config = {}
        scheduled_tasks = sched_config.get("scheduled_tasks") or sched_config.get("SCHEDULED_TASKS", [])
        for task in scheduled_tasks:
            curr_proc = task.get("process_name") or task.get("Process_name")
            if curr_proc == process_name:
                task_mail_config = task.get("mail") or task.get("MAIL", {})
                break

        with open(action_json_path, 'r', encoding='utf-8') as f:
            action_data = json.load(f)
        smtp_config = action_data.get("smtp_config", {})
        
        if not smtp_config:
            raise ValueError("Missing 'smtp_config' section in Action.json")
            
        from_email = smtp_config["username"]
        to_email = task_mail_config.get("to", fallback_email if fallback_email else from_email)
        cc_email = task_mail_config.get("cc", "")

        msg = MIMEMultipart()
        msg["From"] = from_email
        msg["To"] = to_email
        if cc_email:
            msg["Cc"] = cc_email
        msg["Subject"] = subject
        
        msg.attach(MIMEText(body_html, "html"))

        server = smtplib.SMTP(smtp_config["host"], smtp_config["port"])
        if smtp_config.get("use_tls", True):
            server.starttls()
            
        server.login(smtp_config["username"], smtp_config["password"])
        recipients = [to_email] + ([cc_email] if cc_email else [])
        server.sendmail(from_email, recipients, msg.as_string())
        server.quit()
        
        log_message(f"✉️ Notification email successfully sent to {to_email}", "INFO")
    except Exception as mail_err:
        log_message(f"❌ Failed to dispatch email notification: {mail_err}", "CRITICAL")

def check_remote_status(task_config, scheduler_path):
    process_name = task_config.get("process_name") or task_config.get("Process_name")

    delay_minutes = task_config.get("delay_times") or task_config.get("Delay_Times") or task_config.get("check_delay_minutes") or task_config.get("Check_Delay_Minutes", 0)
    if delay_minutes > 0:
        log_message(f"⏳ Waiting for {delay_minutes} minute(s) before performing pre-execution file checks...", "INFO")
        time.sleep(delay_minutes * 60)

    raw_dependencies = task_config.get("dependency") or task_config.get("DEPENDENCY", [])
    if isinstance(raw_dependencies, dict):
        dependencies = [raw_dependencies]
    elif isinstance(raw_dependencies, list):
        dependencies = raw_dependencies
    else:
        dependencies = []

    if not dependencies:
        log_message(f"ℹ️ No dependencies defined for {process_name}. Proceeding directly.", "INFO")
        return True

    explorer_visibility = task_config.get("file_explorer_visibility") or task_config.get("FIle_Explorer_visibility", False)

    for idx, dep in enumerate(dependencies, start=1):
        target_dep_process = dep.get("process_name") or dep.get("Process_name")
        status_path_base = dep.get("status_path") or dep.get("Status_path", "")

        log_message(f"🔍 [Dep {idx}/{len(dependencies)}] Validating task target '{target_dep_process}' inside summary.json at: {status_path_base}", "INFO")

        if not status_path_base:
            log_message(f"⚠️ Missing 'status_path' for dependency '{target_dep_process}'. Skipping.", "WARNING")
            continue

        if explorer_visibility:
            if os.path.exists(status_path_base):
                log_message(f"📂 [Visible Mode] Opening Explorer path: {status_path_base}", "INFO")
                subprocess.Popen(f'explorer "{os.path.normpath(status_path_base)}"')
            else:
                log_message(f"⚠️ Cannot open File Explorer. Path does not exist: {status_path_base}", "WARNING")

        summary_file_path = os.path.join(status_path_base, "summary.json")

        if not os.path.exists(summary_file_path):
            log_message(f"❌ Aborting: summary.json completely missing at {summary_file_path}", "ERROR")
            handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
            return False

        try:
            with open(summary_file_path, 'r', encoding='utf-8') as sf:
                summary_data = json.load(sf)
            
            if not isinstance(summary_data, list) or len(summary_data) == 0:
                log_message(f"❌ Error: summary.json at {summary_file_path} is empty or invalid.", "ERROR")
                handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
                return False

            matching_entries = [entry for entry in summary_data if str(entry.get("task")).strip().upper() == str(target_dep_process).strip().upper()]

            if not matching_entries:
                log_message(f"❌ Dependency Error: No record found inside summary.json where task == '{target_dep_process}'. Execution Blocked.", "ERROR")
                handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
                return False

            target_entry = matching_entries[-1]

            extracted_status = {
                "date": target_entry.get("date"),
                "time": target_entry.get("time"),
                "status": target_entry.get("Status") or target_entry.get("result") or target_entry.get("status"),
                "task": target_entry.get("task"),
                "source_process": process_name
            }

            send_to_cross_console(extracted_status)

            field_mapping = {
                "date": extracted_status["date"],
                "time": extracted_status["time"],
                "result": extracted_status["status"],
                "task": extracted_status["task"]
            }

            for rule_field in ["date", "time", "result", "task"]:
                is_enabled = dep.get(rule_field, False)
                if is_enabled is True:
                    actual_val = field_mapping.get(rule_field)
                    
                    if rule_field == "result":
                        if str(actual_val).strip().lower() != "success":
                            log_message(f"⛔ Dependency Error [{target_dep_process}]: 'result' is '{actual_val}' (Not Success). Execution Blocked.", "WARNING")
                            handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
                            return False
                    else:
                        if not actual_val:
                            log_message(f"⛔ Dependency Error [{target_dep_process}]: Required field '{rule_field}' is empty. Execution Blocked.", "WARNING")
                            handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
                            return False

                    log_message(f"🎯 Dynamic Dependency Verified [{target_dep_process}]: '{rule_field}' passed criteria check ({actual_val}).")

        except Exception as e:
            log_message(f"❌ Error decoding summary.json for {target_dep_process}: {e}", "ERROR")
            handle_cdsl_failure(process_name, target_dep_process, scheduler_path)
            return False

    log_message(f"🎯 All ({len(dependencies)}) dynamic dependencies verified successfully for {process_name}. Launching script.")
    return True

def handle_cdsl_failure(process_name, dep_process_name, scheduler_path):
    date_str = datetime.now().strftime("%d-%b-%Y")
    subject = f"FILE NOT DOWNLOADED / DEPENDENCY ALERT: {process_name} [{date_str}]"
    body = f"""
    <html>
    <body>
        <h2 style="color: #d9534f;">Critical Pre-Execution Blockage</h2>
        <p><strong>Process Name:</strong> {process_name}</p>
        <p><strong>Failed Dependency Task:</strong> {dep_process_name}</p>
        <p><strong>Execution Date:</strong> {date_str}</p>
        <p style="font-size: 14px; color: #333;">
            <strong>Reason:</strong> Status flag for <b>{dep_process_name}</b> did not return 'Success', or its task entry was missing inside summary.json.
            The execution pipeline for <b>{process_name}</b> has been safely cancelled.
        </p>
    </body>
    </html>
    """
    send_custom_alert_email(process_name, subject, body, scheduler_path)

def send_failure_email(process_name, error_details, scheduler_path):
    log_message(f"🚨 Initiating failure email protocol for {process_name}...", "WARNING")
    screenshot_path = os.path.join(ACTIVITY_DIR, "failure_screenshot.png")
    try:
        screenshot = ImageGrab.grab()
        screenshot.save(screenshot_path)
    except Exception as img_err:
        log_message(f"Failed screenshot: {img_err}", "ERROR")
        screenshot_path = None

    try:
        with open(scheduler_path, 'r', encoding='utf-8') as f:
            sched_config = json.load(f)
        
        manager_cfg = sched_config.get("manager_config", {})
        configured_action_path = manager_cfg.get("action_json_path")
        action_json_path = resolve_action_json_path(configured_action_path)
        fallback_email = manager_cfg.get("global_alert_fallback", "")
        
        task_mail_config = {}
        scheduled_tasks = sched_config.get("scheduled_tasks") or sched_config.get("SCHEDULED_TASKS", [])
        for task in scheduled_tasks:
            curr_proc = task.get("process_name") or task.get("Process_name")
            if curr_proc == process_name:
                task_mail_config = task.get("mail") or task.get("MAIL", {})
                break

        with open(action_json_path, 'r', encoding='utf-8') as f:
            action_data = json.load(f)
        smtp_config = action_data.get("smtp_config", {})
        
        from_email = smtp_config["username"]
        to_email = task_mail_config.get("to", fallback_email if fallback_email else from_email)
        cc_email = task_mail_config.get("cc", "")
        subject_title = task_mail_config.get("subject") or task_mail_config.get("subject_prefix") or f"CRITICAL FAILURE: {process_name}"

        msg = MIMEMultipart()
        msg["From"] = from_email
        msg["To"] = to_email
        if cc_email:
            msg["Cc"] = cc_email
        msg["Subject"] = f"{subject_title} - Run Failed After Retries"
        
        body = f"""
        <html><body>
            <h2>Scheduler Manager Alert</h2>
            <p><strong>Process:</strong> {process_name}</p>
            <p><strong>Details:</strong> Execution script crashed during processing.</p>
            <pre style="background: #f8f9fa; padding: 10px;">{error_details}</pre>
        </body></html>
        """
        msg.attach(MIMEText(body, "html"))
        
        if screenshot_path and os.path.exists(screenshot_path):
            with open(screenshot_path, 'rb') as img_f:
                msg.attach(MIMEImage(img_f.read(), name=os.path.basename(screenshot_path)))

        server = smtplib.SMTP(smtp_config["host"], smtp_config["port"])
        if smtp_config.get("use_tls", True): server.starttls()
        server.login(smtp_config["username"], smtp_config["password"])
        server.sendmail(from_email, [to_email] + ([cc_email] if cc_email else []), msg.as_string())
        server.quit()
        if screenshot_path and os.path.exists(screenshot_path): os.remove(screenshot_path)
    except Exception as mail_err:
        log_message(f"❌ Failed email dispatch: {mail_err}", "CRITICAL")

def trigger_existing_script(process_name, scheduler_path):
    # Target new activity.exe binary name
    existing_script_exe = os.path.join(ACTIVITY_DIR, "activity.exe")
    
    # Fallback to activity.py if running in raw Python development mode
    if not os.path.exists(existing_script_exe):
        existing_script_exe = os.path.join(ACTIVITY_DIR, "activity.py")

    try:
        with open(scheduler_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        manager_cfg = config.get("manager_config", {})
        
        scheduled_tasks = config.get("scheduled_tasks") or config.get("SCHEDULED_TASKS", [])
        task_config = next(
            (t for t in scheduled_tasks if (t.get("process_name") or t.get("Process_name")) == process_name),
            {"process_name": process_name}
        )
        
        should_retry = manager_cfg.get("retry_on_failure", True)
        if should_retry:
            max_retries = int(task_config.get("retry_count") or task_config.get("RETRY_COUNT") or manager_cfg.get("max_retries", 3))
            retry_delay_seconds = float(task_config.get("retry_time") or task_config.get("RETRY_TIME") or manager_cfg.get("retry_delay_minutes", 5)) * 60
        else:
            max_retries = 1
            retry_delay_seconds = 0

    except Exception as err:
        log_message(f"Error reading configuration: {err}", "WARNING")
        max_retries = 3
        retry_delay_seconds = 300
        task_config = {"process_name": process_name}

    is_valid_to_run = check_remote_status(task_config, scheduler_path)
    if not is_valid_to_run:
        log_message(f"🛑 Terminating run execution chain for {process_name} due to invalid remote state.", "WARNING")
        write_summary_log(process_name, "unsuccess")
        return 

    custom_env = os.environ.copy()
    custom_env["PYTHONIOENCODING"] = "utf-8"
    custom_env["PYTHONUTF8"] = "1"

    for attempt in range(1, max_retries + 1):
        log_message(f"🏃 [Attempt {attempt}/{max_retries}] Starting cross-app execution for {process_name}...")
        try:
            cmd = [existing_script_exe, process_name] if existing_script_exe.endswith(".exe") else [sys.executable, existing_script_exe, process_name]
            
            result = subprocess.run(
                cmd,
                cwd=ACTIVITY_DIR,
                env=custom_env,
                capture_output=True, 
                text=True, 
                encoding="utf-8",
                errors="replace",
                check=True
            )
            if result.stdout:
                log_message(f"Script output:\n{result.stdout.strip()}")
            log_message(f"✅ Success: {process_name} executed successfully.", "INFO")
            write_summary_log(process_name, "success")
            return 
        except subprocess.CalledProcessError as e:
            error_summary = f"Exit code: {e.returncode}\nSTDOUT:\n{e.stdout}\nSTDERR:\n{e.stderr}"
            log_message(f"⚠️ Attempt {attempt} failed for {process_name}.\nError details: {error_summary}", "WARNING")
            if attempt < max_retries:
                log_message(f"⏳ Waiting {int(retry_delay_seconds // 60)} minute(s) before retry...", "INFO")
                time.sleep(retry_delay_seconds)
            else:
                log_message(f"❌ Critical: {process_name} failed all retries.", "CRITICAL")
                write_summary_log(process_name, "unsuccess")
                send_failure_email(process_name, error_summary, scheduler_path)

if __name__ == "__main__":
    log_message("🤖 Manager daemon initializing...", "INFO")
    
    if not os.path.exists(SCHEDULER_PATH):
        log_message(f"❌ Critical Error: Could not locate scheduler.json at: {SCHEDULER_PATH}", "CRITICAL")
        sys.exit(1)

    try:
        with open(SCHEDULER_PATH, 'r', encoding='utf-8') as f: 
            config = json.load(f)
    except Exception as e:
        log_message(f"❌ Critical Error parsing scheduler.json: {e}", "CRITICAL")
        sys.exit(1)

    scheduled_tasks = config.get("scheduled_tasks") or config.get("SCHEDULED_TASKS", [])
    enabled_tasks_count = 0
    completed_tasks = set()

    for task in scheduled_tasks:
        if not task.get("enabled", True): 
            continue
            
        process = task.get("process_name") or task.get("Process_name")
        run_time = task.get("time") or task.get("TIME") or task.get("execution_time") or task.get("EXECUTION_TIME")
        
        if process and run_time:
            enabled_tasks_count += 1
            def create_task_wrapper(p_name):
                def wrapper():
                    trigger_existing_script(p_name, SCHEDULER_PATH)
                    completed_tasks.add(p_name)
                return wrapper

            schedule.every().day.at(run_time).do(create_task_wrapper(process))
            log_message(f"📅 Registered {process} to run daily at {run_time}", "INFO")

    if enabled_tasks_count == 0:
        log_message("ℹ️ No active scheduled tasks discovered. Exiting.", "INFO")
        sys.exit(0)

    while True:
        schedule.run_pending()
        time.sleep(1)
        if len(completed_tasks) >= enabled_tasks_count:
            log_message("🎉 All active scheduled tasks completed. Exiting daemon.", "INFO")
            break
    sys.exit(0)