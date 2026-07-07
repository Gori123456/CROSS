"""
FULL AUTOMATION ID & STRUCTURE INSPECTOR
=========================================
Dumps the full control hierarchy of the foreground window with:
  - class_name
  - control_id (Win32 native ID -> most reliable automation locator for VB6/legacy apps)
  - occurrence index (per class_name, for child_window(found_index=...) matching)
  - AutomationId / Name (from UIA, often blank for VB6 apps)
  - rectangle (screen coordinates)

Also does a ONE-TIME visual labeling pass: screenshots the window and draws
each ThunderRT6CommandButton's control_id on top of it, so you can build a
control_id -> action mapping (e.g. {1: "save", 2: "delete", ...}).

Usage:
    python automation_inspector_full.py
    -> bring target window to front within 3 seconds
"""

import re
import time
from pywinauto import Desktop
import win32gui
import win32process
import psutil
from PIL import ImageGrab, ImageDraw


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_foreground_window_info():
    """Return (hwnd, title, process_name) of the currently active window."""
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd)
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        process_name = psutil.Process(pid).name()
    except Exception:
        process_name = "Unknown"
    return hwnd, title, process_name


def find_pywinauto_window(hwnd):
    """
    Wrap the raw hwnd with pywinauto. Try UIA first (better for modern
    apps/tabs), fall back to win32 if UIA can't resolve it.
    """
    for backend in ["uia", "win32"]:
        try:
            wrapped = Desktop(backend=backend).window(handle=hwnd)
            wrapped.window_text()  # sanity check it actually resolves
            return wrapped, backend
        except Exception:
            continue
    return None, None


def safe_filename(title, suffix="", ext="txt", max_len=60):
    title = title.strip() if title else "UnknownWindow"
    title = re.sub(r'[\\/*?:"<>|]', "_", title)
    title = re.sub(r"\s+", "_", title)
    title = title[:max_len].rstrip("_") or "UnknownWindow"
    return f"automation_{title}{suffix}.{ext}"


# ---------------------------------------------------------------------------
# Full hierarchy dump (text report)
# ---------------------------------------------------------------------------

def dump_control(control, level=0, file=None, class_counter=None):
    """
    Recursively dumps a control and its children.
    class_counter tracks per-class occurrence index at THIS level's sibling group,
    reset for each parent's children (matches pywinauto found_index semantics).
    """
    if class_counter is None:
        class_counter = {}

    try:
        info = control.element_info
        automation_id = (
            getattr(info, "automation_id", "")
            or ""
        )
        control_type = getattr(info, "control_type", "") or ""
        class_name = getattr(info, "class_name", "") or ""
        name = getattr(info, "name", "") or ""

        # Native Win32 control_id -- the most reliable locator for legacy apps
        try:
            control_id = control.control_id()
        except Exception:
            control_id = None

        # occurrence index of this class_name among its siblings (for found_index=)
        occurrence_index = class_counter.get(class_name, 0)
        class_counter[class_name] = occurrence_index + 1

        try:
            rect = control.rectangle()
            rect_str = f"(L{rect.left},T{rect.top},R{rect.right},B{rect.bottom})"
        except Exception:
            rect_str = "N/A"

        has_locator = bool(str(automation_id).strip()) or control_id not in (None, 0)
        marker = " <<<" if has_locator else ""
        star = "★" if has_locator else " "

        line = (
            f"{' ' * level}"
            f"[{star}] "
            f"AutomationId='{automation_id}' | "
            f"ControlId={control_id} | "
            f"ClassOccurrenceIndex={occurrence_index} | "
            f"Name='{name}' | "
            f"ControlType='{control_type}' | "
            f"ClassName='{class_name}' | "
            f"Rect={rect_str}"
            f"{marker}"
        )

        print(line)
        if file:
            file.write(line + "\n")

        child_counter = {}
        for child in control.children():
            dump_control(child, level + 4, file, child_counter)

    except Exception as e:
        error_msg = f"{' ' * level}[ERROR reading element] {e}"
        print(error_msg)
        if file:
            file.write(error_msg + "\n")


# ---------------------------------------------------------------------------
# Visual labeling pass (screenshot with control_id overlays)
# ---------------------------------------------------------------------------

def label_controls_on_screenshot(root_control, target_classes=None, out_path="labeled_controls.png"):
    """
    Screenshots the full screen, then draws a red box + control_id label
    over every control whose class_name is in target_classes
    (default: buttons only). Use this once to build your control_id -> action map.
    """
    if target_classes is None:
        target_classes = {"ThunderRT6CommandButton"}

    img = ImageGrab.grab()
    draw = ImageDraw.Draw(img)
    labeled_count = 0

    def walk(control):
        nonlocal labeled_count
        for child in control.children():
            try:
                cls = child.element_info.class_name or ""
                if cls in target_classes:
                    r = child.rectangle()
                    try:
                        cid = child.control_id()
                    except Exception:
                        cid = "?"
                    draw.rectangle(
                        [r.left, r.top, r.right, r.bottom],
                        outline="red", width=2
                    )
                    label = f"id={cid}"
                    text_y = max(r.top - 14, 0)
                    draw.rectangle(
                        [r.left, text_y, r.left + 8 * len(label), text_y + 12],
                        fill="yellow"
                    )
                    draw.text((r.left, text_y), label, fill="red")
                    labeled_count += 1
            except Exception:
                pass
            walk(child)

    walk(root_control)
    img.save(out_path)
    return labeled_count, out_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print("=" * 60)
    print("  FULL AUTOMATION ID INSPECTOR")
    print("  Bring your target window/tab to the front now!")
    print("  Scanning in 3 seconds...")
    print("=" * 60)
    for i in range(3, 0, -1):
        print(f"  {i}...", end="\r")
        time.sleep(1)
    print("  Scanning active window...                     ")

    hwnd, title, process_name = get_foreground_window_info()

    if not hwnd or not title.strip():
        print("Could not detect a valid foreground window. Aborting.")
        raise SystemExit(1)

    target_window, chosen_backend = find_pywinauto_window(hwnd)

    if target_window is None:
        print(f"Found window '{title}' but couldn't attach pywinauto to it.")
        raise SystemExit(1)

    # ---- 1. Full hierarchy text dump ----
    output_file = safe_filename(title)
    with open(output_file, "w", encoding="utf-8") as f:
        f.write("FULL AUTOMATION ID & STRUCTURE INSPECTOR\n")
        f.write(f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Target Window: {title}\n")
        f.write(f"Process: {process_name}\n")
        f.write(f"Selected Backend: {chosen_backend}\n")
        f.write("★ = Has usable locator (AutomationId or ControlId)   <<< = Highly usable locator target\n")
        f.write("=" * 110 + "\n\n")

    print(f"\nDumping hierarchy using [{chosen_backend}] for: '{title}' ({process_name})")

    with open(output_file, "a", encoding="utf-8") as f:
        dump_control(target_window, file=f)

    print(f"\n✓ Hierarchy saved to: {output_file}")

    # ---- 2. Visual labeling screenshot (buttons by default) ----
    img_file = safe_filename(title, suffix="_labeled", ext="png")
    try:
        count, saved_path = label_controls_on_screenshot(
            target_window,
            target_classes={"ThunderRT6CommandButton"},
            out_path=img_file,
        )
        print(f"✓ Labeled {count} button(s) on screenshot: {saved_path}")
        print("  Open this image to see each button's control_id overlaid on it.")
        print("  Use that to build a mapping, e.g.:")
        print("      BUTTON_MAP = {1: 'save', 2: 'delete', 3: 'print', ...}")
    except Exception as e:
        print(f"[!] Could not generate labeled screenshot: {e}")

    print("\nDone. For automation, locate controls like this:")
    print("  target_window.child_window(control_id=1, class_name='ThunderRT6CommandButton').click_input()")

if __name__ == "__main__":
    main()