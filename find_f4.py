#!/usr/bin/env python3
import evdev
import sys
import json
import os

CONFIG_FILE = "app_config.json"

def list_devices():
    devices = [evdev.InputDevice(path) for path in evdev.list_devices()]
    print("\nDostępne urządzenia wejściowe:")
    for i, dev in enumerate(devices):
        print(f"{i}: {dev.name} ({dev.path})")
    return devices

def select_device(devices):
    while True:
        try:
            selection = input("\nWybierz numer swojej klawiatury (np. 0): ")
            index = int(selection)
            if 0 <= index < len(devices):
                return devices[index]
            else:
                print("Nieprawidłowy numer.")
        except ValueError:
            print("Wpisz cyfrę.")

def detect_key(device):
    print(f"\nNasłuchiwanie na urządzeniu: {device.name}")
    print("PROSZĘ TERAZ NACISNĄĆ I PUŚCIĆ DOCELOWY KLAWISZ 'F4' (lub inny)...")
    print("(Naciśnij Ctrl+C aby przerwać jeśli nic się nie dzieje)")
    
    print("(Naciśnij Ctrl+C aby przerwać jeśli nic się nie dzieje)")
    
    # Give user time to release 'Enter' after selection
    import time
    time.sleep(2)
    
    # Flush existing events
    while device.read_one() is not None:
        pass

    try:
        found_key = None
        for event in device.read_loop():
            if event.type == evdev.ecodes.EV_KEY:
                if event.value == 1: # Key Down
                    found_key = event.code
                    print(f"Wykryto kod klawisza: {found_key} ({evdev.ecodes.keys[found_key]})")
                    break
    except KeyboardInterrupt:
        print("\nPrzerwano.")
    
    return found_key

def main():
    print("=== Konfiguracja Klawisza Ustawień (F4) ===")
    print("Wybierz urządzenie (swoją fizyczną klawiaturę):")

    try:
        devices = list_devices()
    except PermissionError:
        print("Brak uprawnień. Uruchom przez sudo.")
        sys.exit(1)
        
    device = select_device(devices)

    key_code = detect_key(device)
    
    if key_code is None:
        print("Nie wykryto klawisza.")
        sys.exit(1)
        
    print(f"\nZapisuję kod klawisza Settings: {key_code}")
    
    config = {}
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            config = json.load(f)

    config['settings_key_code'] = key_code
    
    # Remove old keys if present
    config.pop("azure_key", None)
    config.pop("openrouter_key", None)
    config.pop("google_key", None)

    # Ensure other fields exist with defaults
    if 'llm_provider' not in config:
        config['llm_provider'] = "openrouter"
    if 'system_prompts' not in config:
        config['system_prompts'] = ["", "", "", "", ""]
    if 'active_prompt_index' not in config:
        config['active_prompt_index'] = -1

    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=4)
    
    print(f"\nZaktualizowano {CONFIG_FILE}.")

if __name__ == "__main__":
    main()
