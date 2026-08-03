import re
import time
import os
import sys
import base64
from datetime import datetime, timedelta
from pywinauto import Desktop
from pywinauto.keyboard import send_keys
from pywinauto.findwindows import ElementNotFoundError
from PIL import ImageGrab

def capture_screenshot(filepath):
    """
    Captures desktop screen and saves directly to a dynamic, client-independent path.
    Returns the absolute path of the saved image on success.
    """
    try:
        # Create directory recursively on the client system if it doesn't exist
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        
        screenshot = ImageGrab.grab()
        screenshot.save(filepath)
        print(f"📸 Screenshot saved successfully at: {filepath}")
        return os.path.abspath(filepath)
    except Exception as e:
        print(f"⚠️ Failed to capture screenshot: {e}")
        return None

# Resolves directory pointers cleanly within PyInstaller or standard Python execution
def get_activity_dir():
    """
    Resolves the actual location of the activity directory whether running
    via plain python script or as a compiled PyInstaller executable.
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ACTIVITY_DIR = get_activity_dir()
PAGES_DIR = os.path.join(ACTIVITY_DIR, "pages")

# Add paths to sys.path dynamically
for p in (PAGES_DIR, ACTIVITY_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

# Direct module imports (No 'activity.' prefix to prevent PyInstaller import crashes)
from logger_config import setup_logger
from screen_recorder import ScreenRecorder, build_batch_folder_name
from screenshot_util import capture_screenshot
from mail_sender import send_batch_report_email

logger = setup_logger()

# Main output directory anchored dynamically to the real activity directory
BASE_OUTPUT_DIR = os.path.join(ACTIVITY_DIR, "Screenshots")

def resolve_password_value(val):
    """Decodes Base64 if valid; returns plain text as-is if not."""
    if not val or not isinstance(val, str):
        return str(val) if val is not None else ""
    clean_val = val.strip()
    if len(clean_val) % 4 != 0 or len(clean_val) < 4:
        return clean_val
    try:
        decoded_bytes = base64.b64decode(clean_val, validate=True)
        decoded_str = decoded_bytes.decode('utf-8')
        if decoded_str.isprintable():
            return decoded_str
        return clean_val
    except Exception:
        return clean_val

def parse_relative_date(date_token, date_format="%d%m%Y"):
    """
    Parses dynamic date tokens such as 't', 't-1', 't+2' into specific string formats.
    e.g. 't' -> Today
         't-1' -> Yesterday
    """
    date_token = str(date_token).strip().lower()
    
    # Baseline is today
    target_date = datetime.now()
    
    if date_token.startswith("t"):
        modifier = date_token[1:]  # Extracts '-1', '+2', etc.
        if modifier:
            try:
                # Calculate delta offset based on operator sign
                days_offset = int(modifier)
                target_date += timedelta(days=days_offset)
            except ValueError:
                pass  # Fallback to today if string structure is corrupted
        
        return target_date.strftime(date_format)
    
    # Return raw text fallback if token syntax is not recognized
    return date_token


def _derive_menu_name(step):
    if 'name' in step and step['name']:
        return step['name']
    desc = step.get('description', '')
    cleaned = re.sub(r'^Click\s+', '', desc, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s+Menu Item$', '', cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def handle_administration(main_window, process_config, global_config=None, process_name="Process"):
    if isinstance(process_config, dict):
        steps = process_config.get("steps", [])
        mail_config = process_config.get("mail")
    else:
        steps = process_config
        mail_config = None

    last_client_value = None
    current_batch_name = None
    current_json_date = None
    current_client_value = None
    current_exec_time = None

    skip_until_next_batch = False
    import_failed = False
    failure_reason = ""

    # Helper to resolve SMTP settings cleanly across configurations
    smtp_config = (global_config or {}).get("email_settings") or (global_config or {}).get("smtp_config") or {}

    menu_steps = [s for s in steps if s.get('control_type') == "MenuItem" and s.get('action') == "click"]
    other_steps = [s for s in steps if s.get('control_type') != "MenuItem" or s.get('action') != "click"]

    if menu_steps:
        logger.info("Processing top-level application menu navigation...")
        menu_names = []
        for step in menu_steps:
            name = _derive_menu_name(step)
            if name:
                menu_names.append(name)
            elif str(step.get('automation_id')) == "226" or "Import" in step.get('description', ''):
                menu_names.append("Import")

        menu_path = " -> ".join(menu_names)
        logger.info(f"Resolved JSON action sequence into menu path: {menu_path}")

        try:
            main_window.set_focus()
            time.sleep(0.5)
            # Standard Native Menu Selection
            main_window.menu_select(menu_path)
            logger.info(f"Successfully navigated workflow path: '{menu_path}'")
            time.sleep(2.0)
        except Exception as e:
            logger.warning(f"Native menu selection failed ({e}). Executing explicit UI Automation target selection...")
            
            desktop = Desktop(backend="uia")
            
            try:
                # Step 1: Open Administration Menu
                main_window.set_focus()
                admin_menu = main_window.child_window(title="Administration", control_type="MenuItem")
                admin_menu.click_input()
                time.sleep(0.5)

                # Step 2: Expand Utilities Sub-menu
                utilities_menu = desktop.window(title="Administration").child_window(title="Utilities", control_type="MenuItem")
                utilities_menu.click_input()
                time.sleep(0.5)

                # Step 3: Exact Title Matching to target "Import" ONLY (Ignoring "Signature Import")
                import_item = desktop.window(title="Utilities").child_window(
                    title="Import", 
                    control_type="MenuItem",
                    exact_title=True
                )
                import_item.click_input()
                logger.info("Successfully dispatched target 'Import' click via strict title matching.")
                time.sleep(2.5)
            except Exception as uia_err:
                logger.warning(f"UIA menu selection failed: {uia_err}. Transmitting fallback shortcut key sequence...")
                # Direct shortcut fallback for Import
                send_keys("^i")
                time.sleep(2.5)

    recorder = ScreenRecorder()

    try:
        for index, step in enumerate(other_steps):
            action = step.get('action')
            desc = step.get('description', '')

            if skip_until_next_batch:
                if action in ["select_dropdown", "switch_tab", "click_close"]:
                    logger.info(f"Resetting error bypass flag. Found next setup action configuration entry: {action}")
                    skip_until_next_batch = False
                else:
                    logger.info(f"Skipping dependency step due to previous File-Not-Found state: {desc}")
                    continue

            # --- Handle Tab Switching ---
            if action == "switch_tab":
                logger.info(f"Executing Tab Switch Step: {desc}")
                try:
                    import_window = None
                    logger.info("Polling for 'Import File' sub-window frame...")
                    
                    # Check up to 10 seconds for the window to render
                    for _ in range(10):
                        try:
                            win = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                            if win.exists():
                                import_window = win
                                break
                        except Exception:
                            pass
                        time.sleep(1.0)

                    if import_window is None:
                        raise ElementNotFoundError("Could not locate 'Import File' sub-window after menu selection.")

                    import_window.set_focus()
                    time.sleep(0.4)

                    tab_control = import_window.child_window(class_name="SSTabCtlWndClass", control_type="Pane")
                    tab_control.set_focus()
                    time.sleep(0.4)

                    tab_control.type_keys("{RIGHT}")
                    logger.info("Successfully switched to 'Selected File' tab layout view.")
                    time.sleep(1.0)
                except Exception as e:
                    logger.error(f"Failed to dynamically process tab change: {e}", exc_info=True)
                    raise RuntimeError(f"Failed to dynamically process tab change: {e}")

            # --- Handle Dropdown Selections ---
            elif action == "select_dropdown":
                logger.info(f"Executing Dropdown Selection Step: {desc}")
                import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                active_combo = import_window.child_window(auto_id=str(step['automation_id']), control_type="ComboBox").wrapper_object()

                try:
                    active_combo.set_focus()
                    time.sleep(0.3)
                    active_combo.select(step['value'])
                    logger.info(f"Successfully selected dropdown item: '{step['value']}'")
                    if str(step.get('automation_id')) == "19":
                        last_client_value = step['value']
                    time.sleep(0.5)
                except Exception as e:
                    logger.warning(f"Direct selection bypassed: {e}. Executing drop-down list traversal...")
                    try:
                        active_combo.set_focus()
                        time.sleep(0.2)
                        active_combo.click_input()
                        time.sleep(0.5)

                        target_value = step['value']
                        active_combo.type_keys("{HOME}")
                        time.sleep(0.3)

                        matched = False
                        for _ in range(30):
                            current_text = active_combo.window_text()
                            if target_value.lower() in current_text.lower() or current_text == "":
                                matched = True
                                logger.info(f"Positioned successfully on target value option: '{current_text}'")
                                break

                            active_combo.type_keys("{DOWN}")
                            time.sleep(0.15)

                        if not matched:
                            active_combo.type_keys("^a{BACKSPACE}" + target_value, with_spaces=True)
                            logger.info("Re-routed selection to direct entry string fallback.")

                        if str(step.get('automation_id')) == "19":
                            last_client_value = target_value

                        time.sleep(0.8)
                    except Exception as critical_err:
                        logger.error(f"Could not interact with ComboBox target {step['automation_id']}: {critical_err}", exc_info=True)
                        raise RuntimeError(f"Could not interact with ComboBox target {step['automation_id']}: {critical_err}")

            # --- Handle Date Entry Fields ---
            elif action == "type_date":
                logger.info(f"Executing Date Mask Text Selection Step: {desc}")
                try:
                    import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                    date_field = import_window.child_window(
                        class_name=step['class_name'],
                        control_type=step['control_type'],
                        found_index=step.get('class_occurrence_index', 0)
                    )
                    date_field.set_focus()
                    time.sleep(0.2)

                    date_field.click_input(coords=(5, 10))
                    time.sleep(0.2)

                    date_field.type_keys("{DELETE}" * 8, with_spaces=False)
                    time.sleep(0.2)

                    date_str = parse_relative_date(step['value'], "%d%m%Y")
                    date_field.type_keys(date_str, with_spaces=False)
                    logger.info(f"Successfully structured transaction date field to: {date_str}")
                    time.sleep(0.5)
                except Exception as e:
                    logger.error(f"Failed writing target automation date format string value: {e}", exc_info=True)
                    raise RuntimeError(f"Failed writing target automation date format string value: {e}")

            # --- Handle Browse Clicks and Explorer Navigation Window ---
            elif action == "click_browse":
                logger.info(f"Executing File Browse and File Dialog Target Step: {desc}")

                raw_folder_token = step.get("target_folder", "unspecified_date")
                json_date = parse_relative_date(raw_folder_token, "%d%b%Y")
                
                exec_time_str = datetime.now().strftime("%H-%M-%S")
                batch_name = build_batch_folder_name(
                    process_name=process_name,
                    json_date=json_date,
                    client_value=last_client_value or "unspecified_client",
                    exec_time=exec_time_str,
                )
                recorder.start(batch_name)

                current_batch_name = batch_name
                current_json_date = json_date
                current_client_value = last_client_value or "unspecified_client"
                current_exec_time = exec_time_str

                try:
                    import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                    browse_btn = import_window.child_window(auto_id=str(step['automation_id']), control_type="Button")
                    browse_btn.click()
                    logger.info("Browse clicked. Waiting for system file picker dialog layer window...")
                    time.sleep(1.5)

                    desktop = Desktop(backend="uia")
                    dialog = desktop.window(title="Select a file to be imported", control_type="Window")
                    dialog.set_focus()
                    time.sleep(0.5)

                    base_directory = global_config.get("main_file_path", "D:\\REPORTS\\REPORTS\\1\\38600")
                    target_subfolder = json_date
                    target_pattern = step.get("target_file_pattern")

                    if not target_subfolder or not target_pattern:
                        raise ValueError("Missing 'target_folder' or 'target_file_pattern' in the step JSON configuration.")

                    logger.info(f"Navigating dynamically to base directory path: {base_directory}")
                    dialog.type_keys("%d", with_spaces=True)
                    time.sleep(0.4)
                    dialog.type_keys(base_directory + "{ENTER}", with_spaces=False)
                    time.sleep(1.5)

                    list_view = dialog.child_window(control_type="List", title="Items View")

                    logger.info(f"Actively opening target folder from JSON: '{target_subfolder}'")
                    final_target_directory = os.path.join(base_directory, target_subfolder)
                    
                    try:
                        folder_item = list_view.child_window(title=target_subfolder, control_type="ListItem")
                        folder_item.double_click_input()
                        time.sleep(1.5)
                    except Exception as e:
                        logger.error(f"CRITICAL ERROR: Date Folder '{target_subfolder}' not visible or missing on system context path: {e}")
                        
                        if recorder.is_active():
                            recorder.stop()

                        day_folder = datetime.now().strftime("%Y-%m-%d")
                        screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                        os.makedirs(screenshot_folder, exist_ok=True)
                        screenshot_path = os.path.join(screenshot_folder, f"CRITICAL_FOLDER_NOT_FOUND_{datetime.now().strftime('%H-%M-%S')}.png")
                        
                        actual_saved_path = capture_screenshot(screenshot_path) or screenshot_path
                        logger.info(f"Screenshot verified on disk: {os.path.exists(actual_saved_path)} -> {actual_saved_path}")

                        # Safely close open modal frames
                        try:
                            dialog.close()
                            time.sleep(0.5)
                        except Exception:
                            pass

                        try:
                            import_window.set_focus()
                            time.sleep(0.2)
                            send_keys("^{F4}")
                            time.sleep(0.5)
                        except Exception:
                            pass

                        table_rows = [
                            ("Process Status", "FAILED - DATE FOLDER NOT FOUND"),
                            ("Process Name", process_name),
                            ("Expected Target Location Folder", target_subfolder),
                            ("Full Base Directory Path Context", final_target_directory),
                            ("System Execution Time Stamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                        ]

                        try:
                            send_batch_report_email(
                                smtp_config=smtp_config,
                                mail_config=mail_config,
                                table_rows=table_rows,
                                screenshot_path=actual_saved_path,
                                default_subject=f"CRITICAL ERROR: Date Folder Not Found - Skipping {process_name}",
                            )
                        except Exception as email_err:
                            logger.error(f"Failed dispatching error report email: {email_err}")

                        return  # Return cleanly out of task loop

                    target_file_name = ""
                    if os.path.exists(final_target_directory):
                        for file_name in os.listdir(final_target_directory):
                            lower_name = file_name.lower()
                            if lower_name.startswith(target_pattern.lower()) and (lower_name.endswith(".csv") or lower_name.endswith(".txt")):
                                target_file_name = file_name
                                break

                    if not target_file_name:
                        logger.error(f"CRITICAL ERROR: No file matching prefix filter '{target_pattern}' found in folder '{target_subfolder}'!")
                        
                        if recorder.is_active():
                            recorder.stop()

                        day_folder = datetime.now().strftime("%Y-%m-%d")
                        screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                        os.makedirs(screenshot_folder, exist_ok=True)
                        screenshot_path = os.path.join(screenshot_folder, f"CRITICAL_FILE_NOT_FOUND_{datetime.now().strftime('%H-%M-%S')}.png")
                        capture_screenshot(screenshot_path)

                        try:
                            dialog.close()
                            time.sleep(0.5)
                        except Exception:
                            pass
                            
                        try:
                            import_window.set_focus()
                            time.sleep(0.2)
                            send_keys("^{F4}")
                        except Exception:
                            pass

                        table_rows = [
                            ("Process Status", "FAILED - FILE NOT FOUND (SKIPPED)"),
                            ("Process Name", process_name),
                            ("Expected Folder Location", target_subfolder),
                            ("Missing File Pattern Filter", target_pattern),
                            ("Client Metadata Context", current_client_value),
                            ("System Execution Time Stamp", current_exec_time),
                        ]
                        
                        try:
                            send_batch_report_email(
                                smtp_config=smtp_config,
                                mail_config=mail_config,
                                table_rows=table_rows,
                                screenshot_path=screenshot_path,
                                default_subject=f"CRITICAL ERROR: Import Batch File Not Found - Skipping {process_name}",
                            )
                        except Exception as email_err:
                            logger.error(f"Failed to transmit error alert email: {email_err}")

                        sys.exit(1)

                    logger.info(f"Dynamic match found for pattern '{target_pattern}': '{target_file_name}'")
                    logger.info("Selecting file control item inside 'Items View' layout container...")

                    file_item = list_view.child_window(title=target_file_name, control_type="ListItem")
                    file_item.click_input()
                    time.sleep(0.5)

                    logger.info("Confirming file selection via native dialogue 'Open' button action.")
                    dialog.child_window(auto_id="1", title="Open", control_type="Button").click()
                    logger.info("Local path targeting complete for item file selection workflow.")
                    time.sleep(1.0)

                except SystemExit:
                    raise
                except Exception as e:
                    logger.error(f"Failed coordinating system native Explorer browse frame components: {e}", exc_info=True)
                    raise RuntimeError(f"Failed coordinating system native Explorer browse frame components: {e}")

            # --- Handle Final Import Process Button Click Execution ---
            elif action == "click_import":
                logger.info(f"Executing Process Confirmation Target Step: {desc}")
                try:
                    import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                    frame_container = import_window.child_window(auto_id="14", control_type="Group")
                    import_action_btn = frame_container.child_window(auto_id=str(step['automation_id']), control_type="Button")

                    import_action_btn.set_focus()
                    time.sleep(0.2)
                    import_action_btn.click()
                    logger.info("Successfully requested document structural engine processing via final file Import control.")
                    
                    time.sleep(4.0)  
                    
                    desktop = Desktop(backend="uia")
                    
                    try:
                        fatal_dialog = desktop.window(title_re="(?i).*(fatal|error).*", control_type="Window", top_level_only=True)
                        if fatal_dialog.exists(timeout=1.5):
                            failure_reason = fatal_dialog.window_text()
                            logger.warning(f"Detected Application Error Layer Context: '{failure_reason}'")
                            
                            fatal_dialog.set_focus()
                            time.sleep(0.2)
                            send_keys("{ENTER}")
                            
                            import_failed = True
                            time.sleep(2.0)
                    except Exception as dialog_check_err:
                        logger.debug(f"No explicit error frame intercepted: {dialog_check_err}")

                    if import_failed:
                        logger.info("Fatal Error intercepted. Closing the error tab using target button properties...")
                        try:
                            error_tab_window = main_window.window(class_name="ThunderRT6FormDC", top_level_only=False, found_index=0)
                            error_tab_window.set_focus()
                            time.sleep(0.2)
                            
                            error_close_btn = error_tab_window.child_window(
                                auto_id="17", 
                                class_name="ThunderRT6CommandButton", 
                                control_type="Button"
                            )
                            error_close_btn.click_input()
                            logger.info("Successfully closed the newly opened error tab window.")
                        except Exception as close_err:
                            logger.error(f"Direct click on element 17 failed: {close_err}. Sending hardware Alt+c shortcut...")
                            send_keys("%{c}")
                            
                        if recorder.is_active():
                            recorder.stop()

                        day_folder = datetime.now().strftime("%Y-%m-%d")
                        screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                        os.makedirs(screenshot_folder, exist_ok=True)
                        screenshot_path = os.path.join(screenshot_folder, f"IMPORT_FAILURE_CAPTURE_{datetime.now().strftime('%H-%M-%S')}.png")
                        capture_screenshot(screenshot_path)

                        table_rows = [
                            ("Process Status", "FAILED - TRANSACTION ERROR"),
                            ("Process Name", process_name),
                            ("Error Captured", failure_reason if failure_reason else "No transaction is active"),
                            ("Client Context", current_client_value),
                            ("System Execution Time", current_exec_time),
                        ]
                        
                        try:
                            send_batch_report_email(
                                smtp_config=smtp_config,
                                mail_config=mail_config,
                                table_rows=table_rows,
                                screenshot_path=screenshot_path,
                                default_subject=f"CRITICAL ERROR: Import Failed - {process_name}",
                            )
                            logger.info("Failure email notification dispatched completely.")
                        except Exception as email_err:
                            logger.error(f"Failed to transmit error alert email: {email_err}")

                        skip_until_next_batch = True
                        continue
                    else:
                        time.sleep(1.0) 
                        
                except Exception as e:
                    logger.error(f"Failed handling post-browse main automation execution button trigger sequence: {e}", exc_info=True)
                    raise RuntimeError(f"Failed handling post-browse main automation execution button trigger sequence: {e}")

            # --- Handle Waiting for Table Grid Data Load ---
            elif action == "wait_for_table":
                logger.info(f"Executing Table Loading Verification Step: {desc}")
                try:
                    import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                    table_grid = import_window.child_window(class_name="MSHFlexGridWndClass", control_type="Pane", found_index=0)

                    logger.info("Waiting for data grid table initialization...")
                    table_grid.wait('exists', timeout=30)
                    table_grid.wait('ready', timeout=30)
                    time.sleep(1.5)
                    logger.info("Data table successfully loaded and populated with imported values.")
                except Exception as e:
                    logger.error(f"Failed while waiting for processing table to display records: {e}", exc_info=True)
                    raise RuntimeError(f"Failed while waiting for processing table to display records: {e}")

            # --- Handle Final OK/Confirmation Dialog Button Click ---
            elif action == "click_ok":
                logger.info(f"Executing Process Confirmation Target Step: {desc}")
                try:
                    auto_id_val = str(step.get("automation_id", "4"))
                    control_type_val = step.get("control_type", "Button")

                    logger.info(f"Rooting search down from Global Desktop layer via JSON AutomationID: '{auto_id_val}'")
                    desktop = Desktop(backend="uia")

                    target_btn = desktop.window(
                        auto_id=auto_id_val,
                        control_type=control_type_val,
                        top_level_only=False
                    )

                    target_btn.top_level_parent().set_focus()
                    time.sleep(0.2)

                    logger.info("Dispatching native hardware mouse click straight to the OK control container...")
                    target_btn.click_input()
                    logger.info("Successfully confirmed transaction process sequence.")
                    time.sleep(1.0)

                except Exception as e:
                    logger.warning(f"Element context locked. Injecting global Enter strike fallback... ({e})")
                    send_keys("{ENTER}")
                    time.sleep(1.0)

                finally:
                    if recorder.is_active():
                        recorder.stop()

                    if current_batch_name and not import_failed:
                        try:
                            day_folder = datetime.now().strftime("%Y-%m-%d")
                            # Use BASE_OUTPUT_DIR consistently for both capture and email
                            screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                            os.makedirs(screenshot_folder, exist_ok=True)
                            
                            target_path = os.path.join(screenshot_folder, f"screenshot_{datetime.now().strftime('%H-%M-%S')}.png")
                            
                            # CAPTURE AND RETRIEVE THE EXACT ABSOLUTE FILE PATH ON DISK
                            actual_saved_path = capture_screenshot(target_path) or target_path

                            table_rows = [
                                ("Process Status", "SUCCESSFUL"),
                                ("Process", process_name),
                                ("Date", current_json_date),
                                ("Client Value", current_client_value),
                                ("Execution Time", current_exec_time),
                            ]
                            
                            send_batch_report_email(
                                smtp_config=smtp_config,
                                mail_config=mail_config,
                                table_rows=table_rows,
                                screenshot_path=actual_saved_path,  # PASS GUARANTEED PATH
                                default_subject=f"Import Batch Report - {process_name}",
                            )
                        except Exception as e:
                            logger.error(f"Failed to capture screenshot / send batch report email: {e}", exc_info=True)

            # --- Handle Container Window Direct Close Action ---
            elif action == "click_close":
                logger.info(f"Executing Inner Tab Close Step: {desc}")
                try:
                    import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                    try:
                        import_window.set_focus()
                        time.sleep(0.4)
                    except Exception:
                        pass

                    logger.info("Sending internal container close shortcut (Ctrl + F4)...")
                    send_keys("^{F4}")
                    logger.info("Successfully requested closure of the 'Import File' sub-window frame.")
                    time.sleep(2.0)
                except Exception as e:
                    logger.error(f"Fallback close shortcut failed: {e}", exc_info=True)

    finally:
        if recorder.is_active():
            recorder.stop()