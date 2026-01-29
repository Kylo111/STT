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

def audio_capture_loop(worker, stop_event):
    def callback(indata, frames, time, status):
        if status:
            print(status)
        worker.write_audio(indata.tobytes())

    try:
        with sd.InputStream(samplerate=16000, channels=1, dtype='int16', callback=callback):
            while not stop_event.is_set():
                sd.sleep(100)
    except Exception as e:
        print(f"Audio Error: {e}")

def main():
    config = load_config()
    device_path = config['device_path']
    key_code = config['key_code']
    
    try:
        # Otwieramy urządzenie w trybie tylko do odczytu, PASYWNIE
        device = evdev.InputDevice(device_path)
    except FileNotFoundError:
        print(f"Nie znaleziono urządzenia: {device_path}")
        sys.exit(1)
    except PermissionError:
        print(f"Brak uprawnień do {device_path}. Uruchom install.sh i przeloguj się.")
        sys.exit(1)
    
    print(f"Uruchamianie serwisu STT (Tryb Pasywny)...")
    print(f"Urządzenie: {device.name}")
    print(f"Nasłuchuję klawisza: {key_code} (F3)")

    # Uruchomienie nakładki graficznej
    ui_pipe_parent, ui_pipe_child = multiprocessing.Pipe()
    ui_process = multiprocessing.Process(target=run_overlay_process, args=(ui_pipe_child,))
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
                        audio_thread = threading.Thread(target=audio_capture_loop, args=(azure_worker, stop_audio_event))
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
