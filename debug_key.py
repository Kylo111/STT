import evdev
from evdev import ecodes
import time

def find_keyboard():
    devices = [evdev.InputDevice(path) for path in evdev.list_devices()]
    for dev in devices:
        if "Apple Internal Keyboard" in dev.name:
            return dev
    return None

def main():
    kbd = find_keyboard()
    if not kbd:
        print("Nie znaleziono klawiatury Apple.")
        return

    print(f"Monitorowanie {kbd.name} ({kbd.path})...")
    print("Wciśnij klawisz F3 (lub ten, który ma działać)...")
    
    try:
        # Non-blocking check for 10 seconds
        start_time = time.time()
        while time.time() - start_time < 10:
            event = kbd.read_one()
            if event:
                if event.type == ecodes.EV_KEY:
                    data = evdev.categorize(event)
                    if data.keystate == 1: # Down
                        print(f"Wciśnięto: {data.keycode} (Code: {data.scancode})")
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    print("Koniec monitorowania.")

if __name__ == "__main__":
    main()
