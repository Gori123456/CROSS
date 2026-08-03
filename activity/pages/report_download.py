import os
import json
import time
import re
import ctypes
import smtplib
import glob
import shutil
import subprocess
import datetime
import sys
import zipfile
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
import win32api
import win32con
import win32gui
from grid_keyboard_nav import find_and_check_row_via_keyboard
from grid_ocr_nav import find_and_check_row_via_ocr
from pywinauto import Application
from pywinauto.keyboard import send_keys
from pywinauto.mouse import click as mouse_click
from PIL import ImageGrab

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

def load_config_profile(filename):
    """Safely handles reading specific JSON profile data maps (PyInstaller compatible)."""
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        
    target_path = os.path.join(base_dir, filename)
    if not os.path.exists(target_path):
        target_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    if not os.path.exists(target_path):
        # Secondary fallback to execution directory
        target_path = os.path.join(os.getcwd(), filename)
        
    if not os.path.exists(target_path):
        raise FileNotFoundError(f"Critical configuration initialization map missing: {filename}")
        
    with open(target_path, "r", encoding="utf-8") as f:
        return json.load(f)

def capture_screenshot(tag_name="Dialog_OK"):
    """Captures desktop screenshot and saves it directly into the activity root 'output' folder."""
    try:
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        output_dir = os.path.join(base_dir, "screenshot")
        os.makedirs(output_dir, exist_ok=True)

        current_time_str = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        file_prefix = f"screenshot_{tag_name}" if tag_name else "screenshot"
        filename = f"{file_prefix}_{current_time_str}.png"
        filepath = os.path.join(output_dir, filename)

        screenshot = ImageGrab.grab()
        screenshot.save(filepath)
        print(f"📸 Dialog OK Screenshot saved successfully at: {filepath}")
        return filepath
    except Exception as e:
        print(f"⚠️ Failed to capture screenshot: {e}")
        return None

def get_date_components(date_str):
    if not date_str or str(date_str).strip() == "":
        return None, None, None

    clean_str = str(date_str).strip().lower()
    today = datetime.date.today()
    target_date = None

    # Formula Parsing (t, t-1, t+2, yesterday, etc.)
    if clean_str in ("t", "today"):
        target_date = today
    elif clean_str == "yesterday":
        target_date = today - datetime.timedelta(days=1)
    elif clean_str == "tomorrow":
        target_date = today + datetime.timedelta(days=1)
    elif clean_str.startswith("t") and ("-" in clean_str or "+" in clean_str):
        try:
            offset_match = re.search(r'[-+]\s*\d+', clean_str)
            if offset_match:
                offset = int(offset_match.group().replace(" ", ""))
                target_date = today + datetime.timedelta(days=offset)
        except Exception:
            target_date = today

    # Standard Date String Parsing (e.g. 27-Jul-2026)
    if not target_date and "-" in clean_str:
        month_map = {
            "jan": "01", "feb": "02", "mar": "03", "apr": "04",
            "may": "05", "jun": "06", "jul": "07", "aug": "08",
            "sep": "09", "oct": "10", "nov": "11", "dec": "12"
        }
        try:
            parts = clean_str.split("-")
            if len(parts) == 3:
                day = parts[0].strip().zfill(2)
                month_word = parts[1].strip().lower()
                year = parts[2].strip()
                month_num = month_map.get(month_word)
                if month_num:
                    return day, month_num, year
        except Exception:
            pass

    # If evaluated via formula rule above
    if target_date:
        day = target_date.strftime("%d")
        month_num = target_date.strftime("%m")
        year = target_date.strftime("%Y")
        return day, month_num, year

    return None, None, None

def resolve_date_string(date_str):
    if not date_str:
        return "Downloaded_Reports"

    normalized = str(date_str).strip().lower()
    today = datetime.date.today()

    if normalized in ("t", "today"):
        target_date = today
    elif normalized == "yesterday":
        target_date = today - datetime.timedelta(days=1)
    elif normalized == "tomorrow":
        target_date = today + datetime.timedelta(days=1)
    elif normalized.startswith("t") and ("-" in normalized or "+" in normalized):
        try:
            offset_match = re.search(r'[-+]\s*\d+', normalized)
            if offset_match:
                offset = int(offset_match.group().replace(" ", ""))
                target_date = today + datetime.timedelta(days=offset)
            else:
                target_date = today
        except Exception:
            target_date = today
    else:
        return normalized.replace("-", "")

    day = target_date.strftime("%d")
    month = target_date.strftime("%b").lower()
    year = target_date.strftime("%Y")
    return f"{day}{month}{year}"

def resolve_date_yyyymmdd(date_str):
    if not date_str:
        return None

    normalized = str(date_str).strip().lower()
    today = datetime.date.today()

    if normalized in ("t", "today"):
        target_date = today
    elif normalized == "yesterday":
        target_date = today - datetime.timedelta(days=1)
    elif normalized == "tomorrow":
        target_date = today + datetime.timedelta(days=1)
    elif normalized.startswith("t") and ("-" in normalized or "+" in normalized):
        offset_match = re.search(r'[-+]\s*\d+', normalized)
        if offset_match:
            offset = int(offset_match.group().replace(" ", ""))
            target_date = today + datetime.timedelta(days=offset)
        else:
            target_date = today
    else:
        day, month, year = get_date_components(normalized)
        if day and month and year:
            try:
                target_date = datetime.date(int(year), int(month), int(day))
            except Exception:
                return None
        else:
            return None

    return target_date.strftime("%Y%m%d")

def send_notification_email(email_settings, subject, body, attachments=None):
    if not email_settings:
        print("⚠️ Email notification skipped: No email_settings found in config.")
        return
    try:
        sender_email = (
            email_settings.get("from_email") or 
            email_settings.get("username") or 
            email_settings.get("sender_email") or 
            email_settings.get("SENDER_EMAIL")
        )
        reporting_email = (
            email_settings.get("reporting_email") or 
            email_settings.get("to") or 
            email_settings.get("REPORTING_EMAIL") or 
            sender_email
        )
        smtp_server = (
            email_settings.get("host") or 
            email_settings.get("smtp_server") or 
            email_settings.get("SMTP_SERVER", "smtp.gmail.com")
        )
        smtp_port = int(
            email_settings.get("port") or 
            email_settings.get("smtp_port") or 
            email_settings.get("SMTP_PORT", 587)
        )
        use_tls = email_settings.get("use_tls", True)
        
        raw_password = (
            email_settings.get("password_enc") or 
            email_settings.get("sender_password_enc") or 
            email_settings.get("sender_password") or 
            email_settings.get("password", "")
        )
        
        # Import Base64 resolver helper
        try:
            from App import resolve_password_value
            sender_password = resolve_password_value(raw_password)
        except ImportError:
            sender_password = raw_password

        msg = MIMEMultipart()
        msg['From'] = sender_email
        msg['To'] = reporting_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))

        # Attach captured Dialog_OK screenshot
        if attachments:
            for filepath in attachments:
                if filepath and os.path.exists(filepath):
                    try:
                        with open(filepath, 'rb') as f:
                            img_data = f.read()
                            img_name = os.path.basename(filepath)
                            image_part = MIMEImage(img_data, name=img_name)
                            msg.attach(image_part)
                            print(f"📎 Attached dialog screenshot to email: {img_name}")
                    except Exception as att_err:
                        print(f"⚠️ Could not attach file {filepath}: {att_err}")

        server = smtplib.SMTP(smtp_server, smtp_port)
        if use_tls:
            server.starttls()
        server.login(sender_email, sender_password)
        server.send_message(msg)
        server.quit()
        print(f"📧 Notification email dispatched successfully to '{reporting_email}': '{subject}'")
    except Exception as e:
        print(f"⚠️ Failed to send notification email: {e}")

def verify_files_silently(directory_path, patterns):
    print(f"🔍 [Background Audit] Checking items in directory: {directory_path}")
    if not os.path.exists(directory_path):
        print(f"⚠️ Target directory missing: {directory_path}")
        return False, patterns

    try:
        downloaded_files = os.listdir(directory_path)
    except Exception as e:
        print(f"⚠️ Error reading directory files: {e}")
        return False, patterns

    missing_patterns = []
    for pattern in patterns:
        if isinstance(pattern, list):
            match_found = False
            for filename in downloaded_files:
                if all(str(sub_segment).strip() in filename for sub_segment in pattern if sub_segment):
                    print(f"   ✓ Multi-part Match Detected: '{filename}' covers patterns {pattern}")
                    match_found = True
                    break
            if not match_found:
                print(f"   ❌ Missing multi-part pattern target match: {pattern}")
                missing_patterns.append(pattern)
        else:
            if not pattern or str(pattern).strip() == "":
                continue
            match_found = any(str(pattern).strip() in filename for filename in downloaded_files)
            if match_found:
                print(f"   ✓ Substring Match Detected for pattern: '*{pattern}*'")
            else:
                print(f"   ❌ Missing pattern target match: '*{pattern}*'")
                missing_patterns.append(pattern)

    success = len(missing_patterns) == 0
    return success, missing_patterns

def verify_files_via_explorer(base_path, date_folder_name, patterns):
    print(f"📂 [UI Explorer Mode] Opening File Explorer target frame for path: {base_path}")
    if not os.path.exists(base_path):
        os.makedirs(base_path, exist_ok=True)

    subprocess.Popen(f'explorer.exe "{base_path}"')
    time.sleep(2.5)

    try:
        explorer_app = Application(backend="uia").connect(path="explorer.exe", title_re=".*", timeout=5)
        explorer_win = explorer_app.top_window()
        explorer_win.set_focus()
        time.sleep(0.5)

        target_folder_path = os.path.join(base_path, date_folder_name) if date_folder_name else base_path
        print(f"🗂️ Navigating Explorer layout view into target folder context -> {target_folder_path}")

        send_keys("%d")
        time.sleep(0.3)
        send_keys(target_folder_path + "{ENTER}", with_spaces=True)
        time.sleep(2.0)

        success, missing = verify_files_silently(target_folder_path, patterns)
        explorer_win.close()
        return success, missing
    except Exception as explorer_err:
        print(f"⚠️ Explorer UI automation error encountered: {explorer_err}. Falling back to background verification logic.")
        full_target_path = os.path.join(base_path, date_folder_name) if date_folder_name else base_path
        return verify_files_silently(full_target_path, patterns)

def _flatten_pattern_tokens(pattern_config):
    tokens = []
    for pattern in pattern_config or []:
        if isinstance(pattern, list):
            if pattern and str(pattern[0]).strip():
                tokens.append(str(pattern[0]).strip())
        else:
            if pattern and str(pattern).strip():
                tokens.append(str(pattern).strip())
    return tokens

def _get_column_bounds(grid, header_name_fragment):
    try:
        headers = grid.descendants(control_type="HeaderItem")
        for h in headers:
            if header_name_fragment.strip().lower() in h.window_text().strip().lower():
                r = h.rectangle()
                return (r.left, r.right)
    except Exception as e:
        print(f"⚠️ Could not read grid headers while locating '{header_name_fragment}': {e}")
    return None

def _get_download_column_x(grid):
    bounds = _get_column_bounds(grid, "download")
    if bounds:
        left, right = bounds
        return (left + right) // 2
    grid_rect = grid.rectangle()
    return grid_rect.right - 45

def scroll_and_click_checkbox(report_win, pattern_config, grid_auto_id="Dt_dngrid",
                               host_file_column_header="Host File Name",
                               max_scrolls=400, scroll_lines=3, settle_pause=0.15):
    tokens = _flatten_pattern_tokens(pattern_config)
    if not tokens:
        print("ℹ️ No file-name pattern tokens available to match against grid rows.")
        return False

    try:
        grid = report_win.child_window(auto_id=grid_auto_id, control_type="Table")
        if not grid.exists(timeout=6):
            print(f"⚠️ Grid with AutomationId '{grid_auto_id}' not found.")
            return False
        grid.set_focus()
    except Exception as e:
        print(f"⚠️ Unable to locate grid '{grid_auto_id}': {e}")
        return False

    try:
        grid.scroll("up", "page", 50)
    except Exception:
        try:
            send_keys("{HOME}")
        except Exception:
            pass
    time.sleep(0.4)

    checkbox_x = _get_download_column_x(grid)
    host_file_bounds = _get_column_bounds(grid, host_file_column_header)
    if host_file_bounds:
        hf_left, hf_right = host_file_bounds
        print(f"ℹ️ '{host_file_column_header}' column bounds resolved: x=[{hf_left}, {hf_right}]")
    else:
        hf_left, hf_right = None, None

    for attempt in range(max_scrolls):
        try:
            cell_elements = grid.descendants(control_type="Text")
        except Exception as e:
            print(f"⚠️ Error enumerating grid cells: {e}")
            cell_elements = []

        matched_cell = None
        matched_text = None
        for cell in cell_elements:
            try:
                if not cell.is_visible():
                    continue
                rect = cell.rectangle()
                if rect.width() <= 0 or rect.height() <= 0:
                    continue

                if hf_left is not None:
                    cell_center_x = (rect.left + rect.right) // 2
                    if not (hf_left <= cell_center_x <= hf_right):
                        continue

                text = cell.window_text().strip()
            except Exception:
                continue
            if text and any(tok in text for tok in tokens):
                matched_cell = cell
                matched_text = text
                break

        if matched_cell is not None:
            row_rect = matched_cell.rectangle()
            row_y_center = (row_rect.top + row_rect.bottom) // 2
            print(f"🎯 Match found after {attempt} scroll step(s) in '{host_file_column_header}' column: '{matched_text}'")
            try:
                mouse_click(button='left', coords=(checkbox_x, row_y_center))
                time.sleep(0.3)
                print("✓ Checkbox clicked via coordinate click.")
                return True
            except Exception as e:
                print(f"⚠️ Failed to click checkbox at computed coords: {e}")
                return False

        try:
            grid.scroll("down", "line", scroll_lines)
        except Exception:
            try:
                send_keys("{DOWN}" * scroll_lines)
            except Exception:
                pass
        time.sleep(settle_pause)

    print(f"⚠️ Reached max_scrolls ({max_scrolls}) without finding a matching row for tokens: {tokens}")
    return False

def click_grid_download_button(*containers, auto_id="cmdDownload", timeout=5):
    for container in containers:
        if container is None:
            continue
        try:
            dl_btn = container.child_window(auto_id=auto_id, control_type="Button")
            if dl_btn.exists(timeout=timeout):
                dl_btn.click_input()
                print("✓ Clicked Download button (cmdDownload).")
                return True
        except Exception:
            continue
    print("⚠️ Could not locate the 'cmdDownload' button in any candidate window.")
    return False

def handle_post_download_dialogs(app, overwrite_wait=4, complete_wait=8):
    dialog_screenshots = []
    try:
        popup = app.top_window()
        title = popup.window_text()
        yes_btn = popup.child_window(title="Yes", control_type="Button")
        if yes_btn.exists(timeout=overwrite_wait):
            print(f"⚠️ Overwrite/confirmation dialog detected ('{title}'). Clicking Yes...")
            yes_btn.click_input()
            time.sleep(1.0)
    except Exception as e:
        print(f"ℹ️ No overwrite confirmation dialog detected: {e}")

    try:
        popup2 = app.top_window()
        title2 = popup2.window_text()
        ok_btn = popup2.child_window(title="OK", control_type="Button")
        if ok_btn.exists(timeout=complete_wait):
            print(f"✓ Download completion dialog detected ('{title2}'). Capturing screenshot before clicking OK...")
            # Capture the exact Report Download OK dialog screen
            ss_path = capture_screenshot("Dialog_OK")
            if ss_path:
                dialog_screenshots.append(ss_path)
            ok_btn.click_input()
            time.sleep(1.0)
    except Exception as e:
        print(f"ℹ️ No download-completion dialog detected: {e}")

    return dialog_screenshots

def extract_and_copy_zip_files(target_directory, global_config=None):
    """
    Finds all .ZIP files in target_directory and dynamically loaded configuration 
    paths from activity.json, extracts them directly into target_directory, and cleans up archives.
    """
    if not os.path.exists(target_directory):
        os.makedirs(target_directory, exist_ok=True)

    # 1. Start with the target directory
    search_dirs = [target_directory]

    # 2. Dynamically add paths from global_config if provided
    if global_config:
        main_path = global_config.get("main_path") or global_config.get("MAIN_PATH")
        if main_path and os.path.exists(main_path):
            search_dirs.append(main_path)

    # 3. Dynamically read activity.json global settings to catch root/staging paths
    try:
        from pages.report_download import load_config_profile
        master_config = load_config_profile("activity.json")
        global_settings = master_config.get("global_app_settings") or master_config.get("GLOBAL_APP_SETTINGS", {})
        
        json_main_path = global_settings.get("main_path") or global_settings.get("MAIN_PATH")
        if json_main_path and os.path.exists(json_main_path) and json_main_path not in search_dirs:
            search_dirs.append(json_main_path)
            
        # Also check active process profiles dynamically from activity.json
        for key, val in master_config.items():
            if isinstance(val, dict):
                proc_path = val.get("main_path") or val.get("MAIN_PATH")
                if proc_path and os.path.exists(proc_path) and proc_path not in search_dirs:
                    search_dirs.append(proc_path)
    except Exception:
        pass

    # 4. Fall back to standard OS Downloads folder dynamically
    user_downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    if os.path.exists(user_downloads) and user_downloads not in search_dirs:
        search_dirs.append(user_downloads)

    print(f"🔍 [ZIP ENGINE] Dynamic extraction search paths: {search_dirs}")

    # Process all detected directories
    for s_dir in search_dirs:
        if not os.path.exists(s_dir):
            continue

        for item in os.listdir(s_dir):
            if item.upper().endswith(".ZIP"):
                zip_path = os.path.join(s_dir, item)
                try:
                    print(f"📦 [ZIP ENGINE] Extracting archive: '{item}' -> '{target_directory}'")
                    with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                        zip_ref.extractall(target_directory)
                    print(f"✓ [ZIP ENGINE] Successfully unzipped '{item}'.")

                    # If the ZIP file was found in a staging/download folder, copy the ZIP itself as well
                    if os.path.abspath(s_dir) != os.path.abspath(target_directory):
                        dst_zip_path = os.path.join(target_directory, item)
                        if not os.path.exists(dst_zip_path):
                            shutil.copy2(zip_path, dst_zip_path)

                except Exception as zip_err:
                    print(f"⚠️ [ZIP ENGINE ERROR] Could not extract '{item}': {zip_err}")

def process_single_report_task(app, report_win, task, task_index, total_tasks, email_settings, global_config):
    module_id = str(task.get("module_id") or task.get("MODULE_ID", "")).strip()
    report_id = str(task.get("report_id") or task.get("REPORT_ID", "")).strip()
    date_from_raw = str(task.get("business_date_from") or task.get("BUSINESS_DATE_FROM", "")).strip()
    date_to_raw = str(task.get("business_date_to") or task.get("BUSINESS_DATE_TO", "")).strip()
    pattern_config = task.get("target_file_pattern") or task.get("TARGET_FILE_PATTERN", [])

    day_from, month_from, year_from = get_date_components(date_from_raw)
    day_to, month_to, year_to = get_date_components(date_to_raw)

    captured_screenshots = []

    print(f"\n--- [Task {task_index}/{total_tasks}] Processing Module: '{module_id}' | Report: '{report_id}' ---")

    # Fill Module ID
    if module_id:
        module_field = report_win.child_window(auto_id="_txt_ModuleID", control_type="Edit")
        module_field.click_input()
        time.sleep(0.1)
        send_keys("{END}" + "{BACKSPACE}" * 8)
        time.sleep(0.1)
        send_keys(module_id, with_spaces=True)

    # Fill Report ID
    if report_id:
        report_field = report_win.child_window(auto_id="_txt_ReportID", control_type="Edit")
        report_field.click_input()
        time.sleep(0.1)
        send_keys("{END}" + "{BACKSPACE}" * 8)
        time.sleep(0.1)
        send_keys(report_id, with_spaces=True)

    # Fill From Date
    if day_from and month_from and year_from:
        date_from_pane = report_win.child_window(auto_id="_Date_from", control_type="Pane")
        date_from_pane.click_input()
        time.sleep(0.1)
        send_keys("{HOME}{LEFT}{LEFT}")
        send_keys(day_from + "{RIGHT}" + month_from + "{RIGHT}" + year_from)

    # Fill To Date
    if day_to and month_to and year_to:
        date_to_pane = report_win.child_window(auto_id="_Date_To", control_type="Pane")
        date_to_pane.click_input()
        time.sleep(0.1)
        send_keys("{HOME}{LEFT}{LEFT}")
        send_keys(day_to + "{RIGHT}" + month_to + "{RIGHT}" + year_to)
        time.sleep(0.3)

    print("Locating download transaction trigger switch...")
    download_btn = report_win.child_window(title="Download", auto_id="_cmd_Download", control_type="Button")
    download_btn.click_input()

    print("✓ Criteria submitted. Waiting for window compilation responses...")
    time.sleep(6)

    # Handle Popup Detours (e.g. Miscellaneous Report dialogs)
    active_popup_win = app.top_window()
    window_title = active_popup_win.window_text()

    if "Miscellaneous Report" in window_title or "Report" in window_title:
        popup_ok_btn = active_popup_win.child_window(title="OK", auto_id="cmd_ok", control_type="Button")
        if popup_ok_btn.exists():
            print("⚠️ DETOUR DETECTED: Acknowledging 'Miscellaneous Report' popup...")
            popup_ok_btn.click_input()
            time.sleep(5)

    time.sleep(2)

    # ============================================================
    # SEQUENTIAL MULTI-FILE SEARCH & DOWNLOAD LOOP
    # ============================================================
    for file_idx, single_pattern in enumerate(pattern_config, start=1):
        pattern_sub_list = [single_pattern]
        print(f"\n🔍 [File {file_idx}/{len(pattern_config)}] Searching for target pattern: {single_pattern}")

        # Always dynamically re-acquire top window handle for ISIN / MDI child grids
        active_grid_win = app.top_window()
        date_token = resolve_date_yyyymmdd(date_from_raw)
        extra_tokens = [date_token] if date_token else None

        # Try original OCR search on top window first, then main report window as fallback
        checkbox_selected = find_and_check_row_via_ocr(
            active_grid_win, pattern_sub_list, grid_auto_id="Dt_dngrid",
            extra_tokens=extra_tokens
        )
        if not checkbox_selected:
            checkbox_selected = find_and_check_row_via_ocr(
                report_win, pattern_sub_list, grid_auto_id="Dt_dngrid",
                extra_tokens=extra_tokens
            )

        if not checkbox_selected:
            print(f"ℹ️ OCR found nothing for {single_pattern}. Trying Keyboard fallback...")
            checkbox_selected = find_and_check_row_via_keyboard(
                active_grid_win, pattern_sub_list, grid_auto_id="Dt_dngrid",
                row_settle=0.45, max_rows=50, extra_tokens=extra_tokens
            )

        if checkbox_selected:
            print(f"🎯 Checkbox ticked for {single_pattern}. Clicking Download button...")
            clicked = click_grid_download_button(active_grid_win, report_win, auto_id="cmdDownload")
            if clicked:
                time.sleep(2.0)
                dialog_ss = handle_post_download_dialogs(app)
                captured_screenshots.extend(dialog_ss)
            else:
                print("⚠️ Checkbox ticked but Download button click failed.")
        else:
            print(f"⚠️ No match found for pattern: {single_pattern}")

        time.sleep(2.0)

    print("⏳ Pausing 8 seconds for background file delivery synchronization pipelines to finalize...")
    time.sleep(8.0)

    # ============================================================
    # STAGE 4: FILE VERIFICATION, ZIP EXTRACTION, AND ARCHIVING
    # ============================================================
    main_path = global_config.get("main_path") or global_config.get("MAIN_PATH")
    clean_folder_date = resolve_date_string(date_from_raw)

    if "ISINRATES" in main_path.upper():
        print("ℹ️ Target directory context resolved as 'ISINRATES'. Bypassing sub-date folder calculation.")
        clean_folder_date = ""

    full_destination_path = os.path.join(main_path, clean_folder_date) if clean_folder_date else main_path
    os.makedirs(full_destination_path, exist_ok=True)

    print(f"🚚 [FILE SYNC] Unzipping and organizing files inside target path: {full_destination_path}")
    
    # PASS global_config DYNAMICALLY
    extract_and_copy_zip_files(full_destination_path, global_config=global_config)
    
    time.sleep(2.0)

    # Automatically extract downloaded ZIP files
    try:
        from pages.report_download import extract_and_copy_zip_files
        extract_and_copy_zip_files(full_destination_path)
    except Exception:
        pass

    try:
        master_config = load_config_profile("activity.json")
        global_settings = master_config.get("global_app_settings") or master_config.get("GLOBAL_APP_SETTINGS", {})
    except Exception:
        global_settings = {}

    show_explorer = global_settings.get(
        "file_explorer_visibility", 
        global_config.get("file_explorer_visibility", global_config.get("FILE_EXPLORER_VISIBILITY", False))
    )
    archive_master_root = global_settings.get("main_path") or global_settings.get("MAIN_PATH", "")

    if show_explorer:
        success, missing = verify_files_via_explorer(main_path, clean_folder_date, pattern_config)
    else:
        success, missing = verify_files_silently(full_destination_path, pattern_config)

    if success and archive_master_root:
        print(f"\n📁 [Archiving Engine] Initializing storage copy processing to root location -> {archive_master_root}")
        current_date_subfolder = resolve_date_string(date_from_raw if date_from_raw else "t")
        full_archive_dest_path = os.path.join(archive_master_root, current_date_subfolder)
        os.makedirs(full_archive_dest_path, exist_ok=True)

        source_lookup_dir = full_destination_path
        
        try:
            available_source_files = os.listdir(source_lookup_dir)
            copied_files_counter = 0

            for file_item in available_source_files:
                src_full_file_path = os.path.join(source_lookup_dir, file_item)
                dst_full_file_path = os.path.join(full_archive_dest_path, file_item)
                
                if os.path.isfile(src_full_file_path):
                    shutil.copy2(src_full_file_path, dst_full_file_path)
                    print(f"   ↳ [Copied] '{file_item}' compiled into master storage -> {full_archive_dest_path}")
                    copied_files_counter += 1

            print(f"✓ [Archiving Engine Completed] Successfully migrated {copied_files_counter} file components.\n")
        except Exception as archive_err:
            print(f"⚠️ Warning: Archiving file transfer processing failed: {archive_err}")

    subject_module_info = f"Module: {module_id or 'Default'}, Report: {report_id or 'Default'}"
    if date_from_raw:
        subject_module_info += f" [{date_from_raw}]"

    attachments_to_send = list(dict.fromkeys(captured_screenshots))

    if success:
        log_msg = f"✅ SUCCESS: All file pattern targets verified securely inside: {full_destination_path}"
        print(log_msg)
        email_body = f"Report Download Automation Update\n\nStatus: SUCCESS\nDetails: {log_msg}\nJob Parameter Details: {subject_module_info}"
        if archive_master_root:
            email_body += f"\nMaster Copy Location: {os.path.join(archive_master_root, resolve_date_string(date_from_raw if date_from_raw else 't'))}"
        send_notification_email(email_settings, f"File Download Successful - {subject_module_info}", email_body, attachments=attachments_to_send)
    else:
        log_msg = f"❌ FAILURE: Verification missing required file patterns {missing} inside destination folder: {full_destination_path}"
        print(log_msg)
        email_body = f"Report Download Automation Update\n\nStatus: FAILED\nDetails: {log_msg}\nJob Parameter Details: {subject_module_info}"
        send_notification_email(email_settings, f"File Download Unsuccessful - {subject_module_info}", email_body, attachments=attachments_to_send)

    print(f"🧹 [Task {task_index} Cleanup] Closing open grid and report frames for next task...")
    try:
        active_grid_win = app.top_window()
        close_btn = active_grid_win.child_window(title="Close", control_type="Button")
        if close_btn.exists(timeout=2):
            close_btn.click_input()
            time.sleep(1.0)
    except Exception:
        pass

    try:
        send_keys("{ESC}")
        time.sleep(0.5)
    except Exception:
        pass

    return True

def execute_report_download_form():
    print("\n--- Initializing Multi-Task Report Generation Pipeline ---")
    try:
        import sys
        if 'active_runtime_config' in sys.modules:
            config_data = sys.modules['active_runtime_config']
        else:
            from App import load_task_toggles
            config_data = load_task_toggles()

        email_settings = config_data.get("email_settings") or config_data.get("EMAIL_SETTINGS", None)
        active_process_name = os.environ.get("ACTIVE_TASK_ID", "process_01").strip().lower()
        
        task_profile = {}
        for k, v in config_data.items():
            if str(k).strip().lower() == active_process_name:
                task_profile = v
                break
        if not task_profile:
            task_profile = config_data

        if not task_profile:
            print("Warning: Specific task configurations missing from active runtime matrix.")
            return False

        global_config = task_profile
        run_download_flag = task_profile.get("run_report_download", task_profile.get("RUN_REPORT_DOWNLOAD", True))
        
        combined_tasks = []
        if run_download_flag:
            print("⚙️ run_report_download is True: Enqueueing download_task structure exclusively.")
            download_list = task_profile.get("download_task") or task_profile.get("TASKS", [])
            combined_tasks.extend(download_list)

        total_tasks = len(combined_tasks)
        print(f"Discovered total filtered task count profile logs: {total_tasks}")

        if total_tasks == 0:
            print("Warning: No active operational tasks enabled inside config matching current toggles.")
            return True

        app = Application(backend="uia").connect(title_re=".*Report Download.*", timeout=5)
        report_win = app.window(title_re=".*Report Download.*")
        report_win.set_focus()
        time.sleep(0.5)

        for index, single_task in enumerate(combined_tasks, start=1):
            process_single_report_task(app, report_win, single_task, index, total_tasks, email_settings, global_config)
            time.sleep(2.0)

        try:
            print("\n🌐 All tasks processed. Redirecting active tab to Home...")
            browser_app = Application(backend="uia").connect(title_re=".*Edge.*|.*Microsoft\u200b Edge.*", timeout=5)
            browser_win = browser_app.top_window()
            browser_win.set_focus()
            time.sleep(0.5)
            send_keys("^l")
            time.sleep(0.5)
            send_keys("http://cdslweb.cdslindia.com/RELIDCDASWEBCORE/Home{ENTER}", with_spaces=True)
            print("✓ Redirection completed successfully!")
            return True
        except Exception as browser_err:
            print(f"  Could not redirect browser session: {browser_err}")
            return False

    except FileNotFoundError as fnf:
        print(f"Setup Conflict Error: {fnf}")
    except Exception as err:
        import traceback
        print(f"\n[Master Processing Interrupt Failure]: {err}")
        traceback.print_exc()
        return False