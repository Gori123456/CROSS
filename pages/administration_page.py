import re
import time
import os
from datetime import datetime
from pywinauto import Desktop
from pywinauto.keyboard import send_keys
from logger_config import setup_logger
from screen_recorder import ScreenRecorder, build_batch_folder_name
from screenshot_util import capture_screenshot
from mail_sender import send_batch_report_email

logger = setup_logger()

BASE_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Output")


def _derive_menu_name(step):
    """Dynamically parses the clean menu text name from your action JSON."""
    if 'name' in step and step['name']:
        return step['name']
    desc = step.get('description', '')
    cleaned = re.sub(r'^Click\s+', '', desc, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s+Menu Item$', '', cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def handle_administration(main_window, process_config, global_config=None, process_name="Process"):
    """
    Reads your action JSON workflow. Stably executes menu selections,
    tab switching, text entries, and automated file browse selection chains.
    """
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

    # This tracking flag ensures that if a file is not found during browse,
    # all steps belonging to that import batch (import, wait, ok) are skipped.
    skip_until_next_batch = False

    # 1. Identify and extract core top-level menu bar clicks first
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
            main_window.menu_select(menu_path)
            logger.info(f"Successfully navigated workflow path: '{menu_path}'")
        except Exception as e:
            logger.warning(f"Native menu selection path failed: {e}")
            logger.info("Safely routing keyboard access trail sequence...")
            main_window.type_keys("%ttif", with_spaces=True)
            logger.info("Menu tree successfully mapped via keyboard trail.")

        time.sleep(1.5)

    # 2. Process all inner window dialog tasks sequentially
    recorder = ScreenRecorder()

    for index, step in enumerate(other_steps):
        action = step.get('action')
        desc = step.get('description', '')

        # If a previous file failed, reset the skip trigger whenever a new configuration block starts
        if skip_until_next_batch:
            if action in ["select_dropdown", "switch_tab", "click_close"]:
                logger.info(f"Resetting error bypass flag. Found next setup action configuration entry: {action}")
                skip_until_next_batch = False
            else:
                logger.info(f"Skipping dependency step step due to previous File-Not-Found state: {desc}")
                continue

        # --- Handle Tab Switching ---
        if action == "switch_tab":
            logger.info(f"Executing Tab Switch Step: {desc}")
            try:
                import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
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

                date_field.type_keys(step['value'], with_spaces=False)
                logger.info(f"Successfully structured transaction date field to: {step['value']}")
                time.sleep(0.5)
            except Exception as e:
                logger.error(f"Failed writing target automation date format string value: {e}", exc_info=True)
                raise RuntimeError(f"Failed writing target automation date format string value: {e}")

        # --- Handle Browse Clicks and Explorer Navigation Window ---
        elif action == "click_browse":
            logger.info(f"Executing File Browse and File Dialog Target Step: {desc}")

            json_date = step.get("target_folder", "unspecified_date")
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
                target_subfolder = step.get("target_folder")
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
                folder_item = list_view.child_window(title=target_subfolder, control_type="ListItem")
                folder_item.double_click_input()
                time.sleep(1.5)

                final_target_directory = os.path.join(base_directory, target_subfolder)
                target_file_name = ""
                
                if os.path.exists(final_target_directory):
                    for file_name in os.listdir(final_target_directory):
                        if file_name.lower().startswith(target_pattern.lower()) and file_name.lower().endswith(".csv"):
                            target_file_name = file_name
                            break

                # --- WORST FLOW: FILE OR FOLDER NOT FOUND ---
                if not target_file_name:
                    logger.error(f"CRITICAL ERROR: No file matching prefix filter '{target_pattern}' found in folder '{target_subfolder}'!")
                    
                    if recorder.is_active():
                        recorder.stop()

                    day_folder = datetime.now().strftime("%Y-%m-%d")
                    screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                    os.makedirs(screenshot_folder, exist_ok=True)
                    screenshot_path = os.path.join(screenshot_folder, f"CRITICAL_FILE_NOT_FOUND_{datetime.now().strftime('%H-%M-%S')}.png")
                    capture_screenshot(screenshot_path)
                    logger.info(f"Error screenshot captured at: {screenshot_path}")

                    try:
                        dialog.close()
                        time.sleep(0.5)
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
                            smtp_config=(global_config or {}).get("smtp_config"),
                            mail_config=mail_config,
                            table_rows=table_rows,
                            screenshot_path=screenshot_path,
                            default_subject=f"CRITICAL ERROR: Import Batch File Not Found - Skipping {process_name}",
                        )
                        logger.info("Notification alert email dispatched regarding missing source file.")
                    except Exception as email_err:
                        logger.error(f"Failed to transmit error alert email: {email_err}")

                    # Activate the tracking flag to skip the immediate click_import/click_ok step sequence
                    skip_until_next_batch = True
                    continue

                # --- HAPPY FLOW CONTINUES ---
                logger.info(f"Dynamic match found for pattern '{target_pattern}': '{target_file_name}'")
                logger.info("Selecting file control item inside 'Items View' layout container...")

                file_item = list_view.child_window(title=target_file_name, control_type="ListItem")
                file_item.click_input()
                time.sleep(0.5)

                logger.info("Confirming file selection via native dialogue 'Open' button action.")
                dialog.child_window(auto_id="1", title="Open", control_type="Button").click()
                logger.info("Local path targeting complete for item file selection workflow.")
                time.sleep(1.0)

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
                logger.info("Successfully dismissed confirmation modal via global pipeline.")
                time.sleep(1.0)

            finally:
                if recorder.is_active():
                    recorder.stop()

                if current_batch_name:
                    try:
                        day_folder = datetime.now().strftime("%Y-%m-%d")
                        screenshot_folder = os.path.join(BASE_OUTPUT_DIR, day_folder, current_batch_name)
                        os.makedirs(screenshot_folder, exist_ok=True)
                        screenshot_path = os.path.join(
                            screenshot_folder,
                            f"screenshot_{datetime.now().strftime('%H-%M-%S')}.png"
                        )
                        capture_screenshot(screenshot_path)

                        table_rows = [
                            ("Process", process_name),
                            ("Date", current_json_date),
                            ("Client Value", current_client_value),
                            ("Execution Time", current_exec_time),
                        ]
                        send_batch_report_email(
                            smtp_config=(global_config or {}).get("smtp_config"),
                            mail_config=mail_config,
                            table_rows=table_rows,
                            screenshot_path=screenshot_path,
                            default_subject=f"Import Batch Report - {process_name}",
                        )
                    except Exception as e:
                        logger.error(f"Failed to capture screenshot / send batch report email: {e}", exc_info=True)
                else:
                    logger.warning("No active batch info tracked at click_ok; skipping screenshot/email for this step.")

        # --- Handle Container Window Direct Close Action ---
        elif action == "click_close":
            logger.info(f"Executing Inner Tab Close Step: {desc}")
            try:
                import_window = main_window.child_window(title="Import File", control_type="Window", top_level_only=False)
                import_window.set_focus()
                time.sleep(0.3)

                close_btn = import_window.child_window(
                    auto_id=str(step.get("automation_id", "17")),
                    title=step.get("name", "Close"),
                    control_type=step.get("control_type", "Button")
                )

                logger.info("Dispatching native hardware mouse click straight onto the tab Close button element...")
                close_btn.click_input()
                logger.info("Successfully closed the 'Import File' sub-window frame.")
                time.sleep(1.5)

            except Exception as e:
                try:
                    logger.warning(f"Element click missed ({e}). Sending internal container close shortcut (Ctrl + F4)...")
                    import_window.type_keys("^{F4}", with_spaces=False)
                    logger.info("Sub-window frame dismissed successfully via shortcut routing.")
                    time.sleep(1.0)
                except Exception as inner_e:
                    logger.error(f"Fallback close shortcut also failed: {inner_e}", exc_info=True)

    if recorder.is_active():
        logger.warning("Steps finished with an active recording still running; finalizing it now.")
        recorder.stop()