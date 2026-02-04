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
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add app folder to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'app'))
from audio_handler import AzureWorker
from llm_handler import LLMHandler
from ui_overlay import run_overlay_process

CONFIG_FILE = "app_config.json"

def load_config():
    if not os.path.exists(CONFIG_FILE):
        print("Brak pliku konfiguracji. Uruchom najpierw find_device_and_key.py")
        sys.exit(1)
    with open(CONFIG_FILE, 'r') as f:
        return json.load(f)

def is_terminal_window():
    try:
        result = subprocess.run(['xdotool', 'getactivewindow', 'getwindowclassname'], 
                              capture_output=True, text=True)
        window_class = result.stdout.strip().lower()
        terminal_classes = ['alacritty', 'kitty', 'gnome-terminal', 'konsole', 'xfce4-terminal', 
                          'terminator', 'xterm', 'mate-terminal', 'lxterminal', 'terminology',
                          'st', 'urxvt', 'foot', 'wezterm']
        return any(term in window_class for term in terminal_classes)
    except (FileNotFoundError, Exception):
        return False

def inject_text(text):
    if not text:
        return
    print(f"Wklejanie tekstu: {text}")
    
    try:
        # Kill any existing wl-copy processes to ensure we take control of the clipboard
        subprocess.run(['pkill', 'wl-copy'], check=False, stderr=subprocess.DEVNULL)
        
        # Use -o (--paste-once) so the process exits after the first paste (our Ctrl+V)
        p = subprocess.Popen(['wl-copy', '-o', '-n'], stdin=subprocess.PIPE)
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
    azure_w = AzureWorker(
        os.getenv('AZURE_SPEECH_KEY', config.get('azure_key')), 
        os.getenv('AZURE_SPEECH_REGION', config.get('azure_region')), 
        config['language']
    )
    
    # Inicjalizacja LLM Handler
    llm_handler = LLMHandler()

    # Inicjalizacja wstrzykiwania (uinput)
    cap = {
        ecodes.EV_KEY: [ecodes.KEY_LEFTCTRL, ecodes.KEY_V, ecodes.KEY_LEFTSHIFT]
    }
    try:
        ui_dev = uinput.UInput(cap, name='AzureSTT-Injector')
    except PermissionError:
        print("Brak uprawnień do /dev/uinput. Tekst zostanie tylko skopiowany do schowka.")
        ui_dev = None

    recording = False
    stop_audio_event = threading.Event()
    audio_thread = None

    settings_key_code = config.get('settings_key_code')
    print(f"Nasłuchuję klawisza Settings: {settings_key_code} (F4)")
    print("Gotowy. Aplikacja działa w tle.")

    try:
        # Pętla bez grab() - całkowita przezroczystość
        for event in device.read_loop():
            if event.type == ecodes.EV_KEY:
                # Obsługa klawisza STT (F3)
                if event.code == key_code:
                    if event.value == 1: # Wciśnięcie
                        if not recording:
                            print("Start Nagrywania...")
                            recording = True
                            ui_pipe_parent.send("SHOW")
                            
                            # Reload config to ensure language changes are picked up? 
                            # For Azure worker we might need restart if lang changed. 
                            # For optimization keep current unless needed.
                            
                            azure_w = AzureWorker(
                                os.getenv('AZURE_SPEECH_KEY', config.get('azure_key')), 
                                os.getenv('AZURE_SPEECH_REGION', config.get('azure_region')), 
                                config['language']
                            )
                            azure_w.start()
                            
                            stop_audio_event.clear()
                            audio_thread = threading.Thread(target=audio_capture_loop, args=(azure_w, stop_audio_event, input_device))
                            audio_thread.start()

                    elif event.value == 0: # Puszczenie
                        if recording:
                            print("Stop Nagrywania...")
                            recording = False
                            # Don't hide yet, might be processing
                            # ui_pipe_parent.send("HIDE") 
                            
                            stop_audio_event.set()
                            if audio_thread:
                                audio_thread.join()
                            
                            recognized = azure_w.stop_and_get_text()
                            
                            if recognized:
                                # Start LLM Processing Phase
                                # Reload config to get latest prompts
                                current_config = load_config()
                                active_idx = current_config.get('active_prompt_index', -1)
                                prompts = current_config.get('system_prompts', [])
                                
                                final_text = recognized
                                
                                if active_idx >= 0 and active_idx < len(prompts):
                                    print(f"Przetwarzanie LLM (Prompt #{active_idx+1})...")
                                    ui_pipe_parent.send("PROCESSING")
                                    
                                    provider = current_config.get('llm_provider', 'openrouter')
                                    if provider == 'openrouter':
                                        api_key_llm = os.getenv('OPENROUTER_API_KEY')
                                    else:
                                        api_key_llm = os.getenv('GOOGLE_API_KEY')
                                        
                                    model = current_config.get('selected_model')
                                    sys_prompt = prompts[active_idx]
                                    
                                    processed = llm_handler.process_text(recognized, provider, api_key_llm, model, sys_prompt)
                                    if processed:
                                        final_text = processed
                                    else:
                                        print("LLM zwrócił pusty wynik, używam oryginału.")
                                
                                ui_pipe_parent.send("HIDE")
                                inject_text(final_text)
                                
                                if ui_dev:
                                    use_terminal_shortcut = is_terminal_window()
                                    time.sleep(0.1)
                                    ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1)
                                    if use_terminal_shortcut:
                                        ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1)
                                    ui_dev.write(ecodes.EV_KEY, ecodes.KEY_V, 1)
                                    ui_dev.syn()
                                    time.sleep(0.05)
                                    ui_dev.write(ecodes.EV_KEY, ecodes.KEY_V, 0)
                                    if use_terminal_shortcut:
                                        ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0)
                                    ui_dev.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)
                                    ui_dev.syn()
                            else:
                                print("Nie rozpoznano tekstu.")
                                ui_pipe_parent.send("HIDE")

                # Obsługa klawisza Ustawień (F4)
                elif event.code == settings_key_code:
                    if event.value == 1: # Wciśnięcie
                        print("Otwieranie okna ustawień...")
                        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), 'app', 'settings_window.py')])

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
