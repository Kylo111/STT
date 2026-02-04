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
    print("PROSZĘ TERAZ NACISNĄĆ I PUŚCIĆ DOCELOWY KLAWISZ (np. F3)...")
    print("(Naciśnij Ctrl+C aby przerwać jeśli nic się nie dzieje)")
    
    # device.grab() # REMOVED for safety
    try:
        found_key = None
        for event in device.read_loop():
            if event.type == evdev.ecodes.EV_KEY:
                # Need Key Up or Down? Let's take Down
                if event.value == 1: # Key Down
                    found_key = event.code
                    print(f"Wykryto kod klawisza: {found_key} ({evdev.ecodes.keys[found_key]})")
                    break
    except KeyboardInterrupt:
        print("\nPrzerwano.")
    # finally:
    #    device.ungrab()
    
    return found_key

def main():
    print("=== Kreator Konfiguracji Klawiatury ===")
    
    # Check permissions
    try:
        devices = list_devices()
    except PermissionError:
        print("\nBŁĄD: Brak uprawnień do odczytu /dev/input/.")
        print("Upewnij się, że dodałeś użytkownika do grupy 'input' i przelogowałeś się.")
        print("Możesz spróbować uruchomić ten skrypt przez 'sudo' tylko dla testu, ale aplikacja powinna działać bez sudo.")
        sys.exit(1)

    if not devices:
        print("\n[!] Wykryto problem z uprawnieniami.")
        print("Nie znaleziono żadnych urządzeń, mimo że pliki w /dev/input/ istnieją.")
        print("Twoje konto prawdopodobnie nie ma jeszcze aktywnych uprawnień grupy 'input'.")
        print("\nROZWIĄZANIE:")
        print("1. Spróbuj uruchomić ten skrypt przez sudo:")
        print("   sudo ./venv/bin/python find_device_and_key.py")
        print("2. LUB wyloguj się z systemu i zaloguj ponownie (aby odświeżyć grupy).")
        sys.exit(1)

    print("\nSzukamy klawiatury. Zazwyczaj ma w nazwie 'Keyboard' lub 'Apple'.")
    selected_device = select_device(devices)

    print(f"\nWybrano: {selected_device.name}")
    key_code = detect_key(selected_device)
    
    if key_code is None:
        print("Nie wykryto klawisza.")
        sys.exit(1)
        
    print(f"\nSukces! Klawisz skonfigurowany.")
    
    # Azure Config
    print("\n--- Konfiguracja Azure ---")
    azure_key = input("Podaj klucz Azure Speech API (zostanie zapisany w .env): ").strip()
    azure_region = input("Podaj region Azure (np. eastus, westeurope): ").strip()
    language = input("Język nagrywania (domyślnie pl-PL): ").strip() or "pl-PL"

    # Save sensitive data to .env
    env_content = {}
    if os.path.exists(".env"):
        with open(".env", "r") as f:
            for line in f:
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    env_content[k] = v
    
    if azure_key:
        env_content["AZURE_SPEECH_KEY"] = azure_key
    if azure_region:
        env_content["AZURE_SPEECH_REGION"] = azure_region
    
    with open(".env", "w") as f:
        for k, v in env_content.items():
            f.write(f"{k}={v}\n")

    config = {
        "device_path": selected_device.path,
        "device_name": selected_device.name,
        "key_code": key_code,
        "azure_region": azure_region or env_content.get("AZURE_SPEECH_REGION", "westeurope"),
        "language": language
    }

    # Preserve other fields if config exists
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            old_config = json.load(f)
            # Remove keys if they were there
            old_config.pop("azure_key", None)
            old_config.pop("openrouter_key", None)
            old_config.pop("google_key", None)
            old_config.update(config)
            config = old_config

    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=4)
    
    print(f"\nZapisano konfigurację do {CONFIG_FILE} oraz klucze do .env.")
    print("Możesz teraz uruchomić aplikację.")

if __name__ == "__main__":
    main()
