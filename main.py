import sys
import os
import json
import time
import subprocess
import threading
import multiprocessing
import evdev
from evdev import uinput, ecodes
import sounddevice as sd

# Add app folder to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'app'))
from audio_handler import AzureWorker
from ui_overlay import run_overlay_process

CONFIG_FILE = "app_config.json"

def load_config():
    if not os.path.exists(CONFIG_FILE):
        print("Brak pliku konfiguracji. Uruchom najpierw find_device_and_key.py")
        sys.exit(1)
    with open(CONFIG_FILE, 'r') as f:
        return json.load(f)

def inject_text(text):
    if not text:
        return
    print(f"Wklejanie tekstu: {text}")
    
    try:
        p = subprocess.Popen(['wl-copy', '-n'], stdin=subprocess.PIPE)
        p.communicate(input=text.encode('utf-8'))
    except FileNotFoundError:
        print("BŁĄD: Nie znaleziono wl-copy.")
        return

def audio_capture_loop(worker, stop_event, device_id=None):
    def callback(indata, frames, time, status):
        if status:
            print(status)
        # Debug: check amplitude
        import numpy as np
        max_val = np.abs(indata).max()
        if max_val > 0:
             # print(f"DEBUG: Audio max amplitude: {max_val}")
             pass
        else:
             print("DEBUG: Captured SILENCE!")
        worker.write_audio(indata.tobytes())

    try:
        with sd.InputStream(device=device_id, samplerate=16000, channels=1, dtype='int16', callback=callback):
            while not stop_event.is_set():
                sd.sleep(100)
    except Exception as e:
        print(f"Audio Error: {e}")

def find_device_by_name(target_name):
    devices = [evdev.InputDevice(path) for path in evdev.list_devices()]
    for dev in devices:
        if dev.name == target_name:
            return dev.path
    return None

def main():
    config = load_config()
    device_name = config.get('device_name', "Apple Inc. Apple Internal Keyboard / Trackpad")
    key_code = config['key_code']
    
    # Próba dynamicznego znalezienia urządzenia
    print(f"Szukanie urządzenia: {device_name}...")
    device_path = find_device_by_name(device_name)
    
    if not device_path:
        # Fallback to config path if name search fails
        device_path = config.get('device_path')
        print(f"OSTRZEŻENIE: Nie znaleziono '{device_name}' po nazwie. Próba użycia ścieżki: {device_path}")

    try:
        device = evdev.InputDevice(device_path)
    except Exception as e:
        print(f"BŁĄD: Nie można otworzyć urządzenia {device_path}: {e}")
        sys.exit(1)
    
    print(f"Uruchamianie serwis STT (Tryb Pasywny)...")
    input_device = None
    try:
        devices = sd.query_devices()
        for i, d in enumerate(devices):
            if 'Analog' in d['name'] and d['max_input_channels'] > 0:
                input_device = i
                print(f"DEBUG: Wybrano mikrofon sprzętowy: {d['name']} (ID: {i})")
                break
        if input_device is None:
             input_device = sd.default.device[0]
             print(f"DEBUG: Używam domyślnego mikrofonu: {input_device}")
    except Exception as e:
        print(f"DEBUG: Błąd detekcji mikrofonu: {e}")
        
    print(f"Urządzenie: {device.name} ({device.path})")
    print(f"Nasłuchuję klawisza: {key_code} (F3)")

    # Uruchomienie nakładki graficznej z opóźnieniem dla stabilności Systemd
    ui_pipe_parent, ui_pipe_child = multiprocessing.Pipe()
    ui_process = multiprocessing.Process(target=run_overlay_process, args=(ui_pipe_child,))
    
    # Dajemy systemowi 2 sekundy na pełne załadowanie GUI przed startem dymka
    time.sleep(2)
    ui_process.start()

    # Inicjalizacja Azure
    azure_worker = AzureWorker(config['azure_key'], config['azure_region'], config['language'])

    # Inicjalizacja wstrzykiwania (uinput)
    cap = {
        ecodes.EV_KEY: [ecodes.KEY_LEFTCTRL, ecodes.KEY_V]
    }
    try:
        ui_dev = uinput.UInput(cap, name='AzureSTT-Injector')
    except PermissionError:
        print("Brak uprawnień do /dev/uinput. Tekst zostanie tylko skopiowany do schowka.")
        ui_dev = None

    recording = False
    stop_audio_event = threading.Event()
    audio_thread = None

    print("Gotowy. Aplikacja działa w tle.")

    try:
        # Pętla bez grab() - całkowita przezroczystość
        for event in device.read_loop():
            if event.type == ecodes.EV_KEY and event.code == key_code:
                if event.value == 1: # Wciśnięcie
                    if not recording:
                        print("Start Nagrywania...")
                        recording = True
                        ui_pipe_parent.send("SHOW")
                        
                        azure_worker = AzureWorker(config['azure_key'], config['azure_region'], config['language'])
                        azure_worker.start()
                        
                        stop_audio_event.clear()
                        audio_thread = threading.Thread(target=audio_capture_loop, args=(azure_worker, stop_audio_event, input_device))
                        audio_thread.start()

                elif event.value == 0: # Puszczenie
                    if recording:
                        print("Stop Nagrywania...")
                        recording = False
                        ui_pipe_parent.send("HIDE")
                        
                        stop_audio_event.set()
                        if audio_thread:
                            audio_thread.join()
                        
                        recognized = azure_worker.stop_and_get_text()
                        
                        if recognized:
                            inject_text(recognized)
                            if ui_dev:
                                time.sleep(0.1)
                                ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1)
                                ui_dev.write(ecodes.EV_KEY, ecodes.KEY_V, 1)
                                ui_dev.syn()
                                time.sleep(0.05)
                                ui_dev.write(ecodes.EV_KEY, ecodes.KEY_V, 0)
                                ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)
                                ui_dev.syn()
                        else:
                            print("Nie rozpoznano tekstu.")

    except KeyboardInterrupt:
        print("Zamykanie...")
    except OSError:
        print("Urządzenie odłączone lub błąd odczytu.")
    finally:
        print("Sprzątanie...")
        ui_pipe_parent.send("EXIT")
        ui_process.join()
        if ui_dev:
            ui_dev.close()

if __name__ == "__main__":
    main()
