import json
import sys
import time
from pywinauto import Application, Desktop
from pywinauto.keyboard import send_keys
from pages.administration_page import handle_administration
from logger_config import setup_logger

logger = setup_logger()

# Fixed configuration keys in the JSON - everything else at the top level
# is treated as a "process" (a named list of administration steps), so the
# JSON can define as many processes as needed (Proces_01, Proces_02, ...)
# without any code changes.
RESERVED_KEYS = {"app_path", "backend", "main_file_path", "auto_close", "common_steps", "smtp_config"}


def get_process_keys(config):
    """Returns every top-level JSON key that represents a runnable process,
    in the same order they appear in the JSON file."""
    return [key for key in config.keys() if key not in RESERVED_KEYS]


def resolve_process_key(config, requested_name):
    """
    Case-insensitive lookup of a process key by name, so
    'python login_automation.py process_01' matches a JSON key of
    'Proces_01', 'PROCES_01', etc. Returns the exact key as written in the
    JSON, or None if nothing matches.
    """
    for key in get_process_keys(config):
        if key.lower() == requested_name.lower():
            return key
    return None


def run_automation(json_file_path, process_name=None):
    with open(json_file_path, 'r') as file:
        config = json.load(file)

    available_processes = get_process_keys(config)
    if not available_processes:
        raise ValueError(f"No process blocks found in '{json_file_path}'. Expected keys other than: {sorted(RESERVED_KEYS)}")

    if process_name:
        matched_key = resolve_process_key(config, process_name)
        if matched_key is None:
            logger.error(
                f"Process '{process_name}' not found in '{json_file_path}'. "
                f"Available processes: {available_processes}"
            )
            raise ValueError(f"Unknown process '{process_name}'. Available processes: {available_processes}")
        processes_to_run = [matched_key]
        logger.info(f"Running single process only: '{matched_key}'")
    else:
        processes_to_run = available_processes
        logger.info(f"No process specified on the command line - running ALL processes in order: {processes_to_run}")

    logger.info(f"Launching application: {config['app_path']}")
    app = Application(backend=config['backend']).start(config['app_path'])
    time.sleep(3)

    main_window = app.window(class_name="ThunderRT6MDIForm")
    login_window = main_window.child_window(class_name="ThunderRT6FormDC", title="Login")

    login_window.wait('visible', timeout=10)
    logger.info("Login window detected successfully.")

    for index, step in enumerate(config['common_steps'], start=1):
        logger.info(f"Executing Login Step {index}: {step['description']}")
        element = login_window.child_window(
            auto_id=step['automation_id'],
            control_type=step['control_type']
        )

        if step['action'] == "type_keys":
            element.set_focus()
            time.sleep(0.1)

            try:
                element.set_text("")
            except Exception:
                pass

            element.click_input()
            element.type_keys("^a{BACKSPACE}", with_spaces=True)
            time.sleep(0.2)

            element.type_keys(step['value'], with_spaces=True, pause=0.05)

        elif step['action'] == "click":
            element.click()

        time.sleep(0.5)

    logger.info("Login sequence completed. Waiting for main application interface...")
    time.sleep(4)

    # Process internal tasks - run every resolved process in order
    for proc_key in processes_to_run:
        logger.info(f"=== Starting process: '{proc_key}' ===")
        try:
            handle_administration(main_window, config[proc_key], global_config=config, process_name=proc_key)
            logger.info(f"=== Completed process: '{proc_key}' ===")
        except Exception as e:
            logger.error(f"Process '{proc_key}' failed: {e}", exc_info=True)
            raise

    # --- ENTIRE APPLICATION AUTO-CLOSE ARCHITECTURE ---
    if config.get("auto_close", False):
        logger.info("'auto_close' is enabled. Initiating main application termination sequence...")
        try:
            main_window.set_focus()
            time.sleep(0.3)
            # Send standard window close signal to the main MDI container
            main_window.type_keys("%{F4}", with_spaces=False)
            logger.info("Exit confirmation dialog triggered. Waiting for response layer...")
            time.sleep(1.5)

            # Use global Desktop layer but allow searching deeper in the UI layout tree
            desktop = Desktop(backend="uia")

            # There can be more than one window titled "Cross" on screen at once
            # (e.g. a leftover/background one plus the real confirmation popup),
            # so find ALL matches instead of assuming there's exactly one.
            candidates = desktop.windows(title="Cross", control_type="Window", top_level_only=False)
            logger.info(f"Found {len(candidates)} window(s) titled 'Cross'. Identifying the real exit-confirmation dialog...")

            exit_prompt = None
            yes_btn = None
            for candidate in candidates:
                try:
                    btn = candidate.child_window(title="Yes", control_type="Button")
                    btn.wrapper_object()  # forces resolution; raises if not present
                    exit_prompt = candidate
                    yes_btn = btn
                    break
                except Exception:
                    continue

            if exit_prompt is None or yes_btn is None:
                raise RuntimeError(
                    f"None of the {len(candidates)} 'Cross' window(s) contained a 'Yes' button."
                )

            exit_prompt.set_focus()
            time.sleep(0.4)

            # Pinpoint the 'Yes' confirmation button control node explicitly
            logger.info("Dispatching native click simulation onto 'Yes' control container...")
            yes_btn.click_input()
            logger.info("Application gracefully terminated successfully.")

        except Exception as e:
            logger.warning(f"Failed to process clean auto-close sequence: {e}", exc_info=True)
            logger.info("Sending backup global keyboard bypass to clear remaining prompts...")
            # Low-level direct keyboard fallback to bypass focus bugs
            send_keys("{LEFT}{ENTER}")


if __name__ == "__main__":
    json_path = "Action.json" # or your dynamic path[cite: 1]
    requested_process = "Process_01" # Default fallback
    
    # Check if '--process' was passed, and pick the item immediately following it
    if "--process" in sys.argv:
        idx = sys.argv.index("--process")
        requested_process = sys.argv[idx + 1]
    elif len(sys.argv) > 1:
        # Fallback if a plain argument was passed instead
        requested_process = sys.argv[1]
        
    run_automation(json_path, process_name=requested_process)