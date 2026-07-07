import json
import time
from pywinauto import Application, Desktop
from pywinauto.keyboard import send_keys
from pages.administration_page import handle_administration

def run_automation(json_file_path):
    with open(json_file_path, 'r') as file:
        config = json.load(file)
    
    print(f"[!] Launching application: {config['app_path']}")
    app = Application(backend=config['backend']).start(config['app_path'])
    time.sleep(3)
    
    main_window = app.window(class_name="ThunderRT6MDIForm")
    login_window = main_window.child_window(class_name="ThunderRT6FormDC", title="Login")
    
    login_window.wait('visible', timeout=10)
    print("[+] Login window detected successfully.")
    
    for index, step in enumerate(config['login_steps'], start=1):
        print(f"[>] Executing Login Step {index}: {step['description']}")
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
        
    print("[+] Login sequence completed. Waiting for main application interface...")
    time.sleep(4) 
    
    # Process internal tasks
    handle_administration(main_window, config['administration_steps'], global_config=config)

    # --- ENTIRE APPLICATION AUTO-CLOSE ARCHITECTURE ---
    if config.get("auto_close", False):
        print("[+] 'auto_close' is enabled. Initiating main application termination sequence...")
        try:
            main_window.set_focus()
            time.sleep(0.3)
            # Send standard window close signal to the main MDI container
            main_window.type_keys("%{F4}", with_spaces=False)
            print("[+] Exit confirmation dialog triggered. Waiting for response layer...")
            time.sleep(1.5)
            
            # Use global Desktop layer but allow searching deeper in the UI layout tree
            desktop = Desktop(backend="uia")
            
            # FIXED: Set top_level_only=False to locate the embedded alert dialog window cleanly
            exit_prompt = desktop.window(title="Cross", control_type="Window", top_level_only=False)
            exit_prompt.set_focus()
            time.sleep(0.4)
            
            # Pinpoint the 'Yes' confirmation button control node explicitly
            yes_btn = exit_prompt.child_window(title="Yes", control_type="Button")
            print("[+] Dispatching native click simulation onto 'Yes' control container...")
            yes_btn.click_input()
            print("[+] Application gracefully terminated successfully.")
            
        except Exception as e:
            print(f"[-] Warning: Failed to process clean auto-close sequence: {e}")
            print("[>] Sending backup global keyboard bypass to clear remaining prompts...")
            # Low-level direct keyboard fallback to bypass focus bugs
            send_keys("{LEFT}{ENTER}")

if __name__ == "__main__":
    json_path = "action.json"
    run_automation(json_path)