import sys
import os
import json
import time
import subprocess
import threading
import multiprocessing
import signal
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

def get_clipboard_content():
    """Read current clipboard content, return None if empty or error."""
    try:
        result = subprocess.run(['wl-paste', '-n'], capture_output=True, timeout=2)
        if result.returncode == 0 and result.stdout:
            return result.stdout
        return None
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
        return None

# Global tracker for wl-copy process (clipboard owner on Wayland)
_wl_copy_proc = None
_wl_copy_lock = threading.Lock()

def _kill_wl_copy():
    """Kill any wl-copy process we own, releasing clipboard ownership."""
    global _wl_copy_proc
    if _wl_copy_proc and _wl_copy_proc.poll() is None:
        try:
            _wl_copy_proc.terminate()
            _wl_copy_proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _wl_copy_proc.kill()
            _wl_copy_proc.wait(timeout=1)
        except Exception:
            pass
        _wl_copy_proc = None

def release_clipboard():
    """Thread-safe: kill wl-copy process to release clipboard ownership."""
    with _wl_copy_lock:
        _kill_wl_copy()
        print("DEBUG: Zwolniono własność schowka (wl-copy killed).")

def set_clipboard(data_bytes):
    """Set clipboard content. Kills any previous wl-copy owner first."""
    global _wl_copy_proc
    with _wl_copy_lock:
        try:
            # Kill previous wl-copy process owned by us
            _kill_wl_copy()
            
            p = subprocess.Popen(['wl-copy', '-n'], stdin=subprocess.PIPE)
            p.communicate(input=data_bytes, timeout=5)
            _wl_copy_proc = p
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception) as e:
            print(f"BŁĄD: Nie udało się ustawić schowka: {e}")

def inject_text(text):
    """Set clipboard to text and return the original clipboard content for later restoration."""
    if not text:
        return None
    print(f"Wklejanie tekstu: {text}")
    
    try:
        # 1. Save the current clipboard content so we can restore it later
        original_clipboard = get_clipboard_content()
        
        # 2. Set our text into the clipboard
        set_clipboard(text.encode('utf-8'))
        
        return original_clipboard
    except Exception as e:
        print(f"BŁĄD: Problem z ustawienia schowka: {e}")
        return None

def _kill_all_stale_wl_copy():
    """Kill ALL wl-copy processes system-wide safely. After suspend they're all broken
    because Gala (Pantheon) doesn't have clipboard persistence. MUST use killall
    instead of pkill -f to avoid accidentally matching other system processes."""
    try:
        # Use exact executable name match to avoid killing innocent processes
        result = subprocess.run(['killall', '-q', 'wl-copy'], 
                              capture_output=True, timeout=3)
        if result.returncode == 0:
            print("DEBUG: Zabito stare procesy wl-copy.")
    except Exception as e:
        print(f"DEBUG: Błąd killall wl-copy: {e}")

def start_sleep_monitor(ui_dev_ref=None, cap=None):
    """Monitor system sleep/wake via gdbus. On sleep: save clipboard, close virtual inputs.
    On wake: kill stale wl-copy processes, restore clipboard, recreate virtual inputs.
    
    Gala (Pantheon compositor) does NOT have clipboard persistence,
    so after suspend all wl-copy processes have dead Wayland connections 
    and block the entire system clipboard. We must kill them and re-serve 
    the saved clipboard data with a fresh process.
    Also, recreating the uinput virtual device on wake prevents Gala/libinput
    from malfunctioning and causing erratic touchpad behavior (phantom clicks).
    """
    saved_clipboard_data = [None]  # mutable container for closure
    
    def _monitor_loop():
        while True:
            try:
                proc = subprocess.Popen(
                    ['gdbus', 'monitor', '--system',
                     '--dest', 'org.freedesktop.login1',
                     '--object-path', '/org/freedesktop/login1'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True
                )
                
                for line in proc.stdout:
                    if 'PrepareForSleep' not in line:
                        continue
                        
                    if 'true' in line.lower():
                        # GOING TO SLEEP — save clipboard content now
                        print("DEBUG: System idzie spać. Zapisuję schowek...")
                        saved_clipboard_data[0] = get_clipboard_content()
                        if saved_clipboard_data[0]:
                            print(f"DEBUG: Schowek zapisany ({len(saved_clipboard_data[0])} bajtów).")
                        else:
                            print("DEBUG: Schowek pusty, nic do zapisania.")
                            
                        # BEZPIECZEŃSTWO: Zamykamy wirtualną klawiaturę przed uśpieniem
                        # Zapobiega to wariowaniu touchpada/Mutter'a po przebudzeniu
                        if ui_dev_ref and ui_dev_ref[0]:
                            try:
                                ui_dev_ref[0].close()
                                ui_dev_ref[0] = None
                                print("DEBUG: Wirtualna klawiatura uinput zamknięta przed snem.")
                            except Exception as e:
                                print(f"DEBUG: Błąd przy zamykaniu uinput: {e}")
                    
                    elif 'false' in line.lower():
                        # WAKING UP — kill all stale wl-copy, restore clipboard
                        print("DEBUG: System wznowiony z uśpienia. Naprawianie schowka...")
                        
                        # Wait a moment for Wayland compositor to stabilize
                        time.sleep(1)
                        
                        # Kill ALL stale wl-copy processes (they have dead connections)
                        _kill_all_stale_wl_copy()
                        
                        # Also clear our tracked process reference
                        with _wl_copy_lock:
                            global _wl_copy_proc
                            _wl_copy_proc = None
                        
                        time.sleep(0.5)
                        
                        # Restore saved clipboard with a fresh wl-copy process
                        if saved_clipboard_data[0]:
                            print("DEBUG: Przywracanie schowka...")
                            set_clipboard(saved_clipboard_data[0])
                            print("DEBUG: Schowek przywrócony po przebudzeniu.")
                        else:
                            print("DEBUG: Brak zapisanych danych schowka do przywrócenia.")
                            
                        # Odtwarzamy wirtualną klawiaturę po ustabilizowaniu systemu
                        if ui_dev_ref and cap and ui_dev_ref[0] is None:
                            try:
                                ui_dev_ref[0] = uinput.UInput(cap, name='AzureSTT-Injector')
                                print("DEBUG: Wirtualna klawiatura uinput odtworzona po przebudzeniu.")
                            except Exception as e:
                                print(f"OSTRZEŻENIE: Nie udało się odtworzyć uinput: {e}")
                
                # If gdbus exits unexpectedly, wait and retry
                proc.wait()
                print("DEBUG: gdbus monitor zakończony. Restart za 5s...")
                time.sleep(5)
                
            except FileNotFoundError:
                print("OSTRZEŻENIE: gdbus nie znaleziony. Monitor uśpienia wyłączony.")
                break
            except Exception as e:
                print(f"DEBUG: Błąd monitora uśpienia: {e}. Restart za 5s...")
                time.sleep(5)
    
    t = threading.Thread(target=_monitor_loop, daemon=True, name='SleepMonitor')
    t.start()
    print("DEBUG: Monitor uśpienia uruchomiony.")
    return t

def audio_capture_loop(worker, stop_event, device_id=None, ui_pipe=None):
    import traceback
    def callback(indata, frames, time, status):
        if status:
            print(status)
        worker.write_audio(indata.tobytes())

    try:
        # 1. First, wait for Azure worker to be ready (it blocks now)
        worker.start()
        
        # 2. Open microphone stream
        with sd.InputStream(device=device_id, samplerate=16000, channels=1, dtype='int16', callback=callback):
            # 3. ONLY NOW, when everything is ready, show the banner
            if ui_pipe:
                ui_pipe.send("SHOW")
                
            while not stop_event.is_set():
                sd.sleep(100)
    except Exception as e:
        print(f"Audio Error: {e}")
        traceback.print_exc()
        # Make sure UI overlay is hidden on error
        if ui_pipe:
            try:
                ui_pipe.send("HIDE")
            except Exception:
                pass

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
        # Prefer default device which is usually routed through PulseAudio/PipeWire
        input_device = sd.default.device[0]
        device_info = sd.query_devices(input_device)
        print(f"DEBUG: Wybrano mikrofon domyślny: {device_info['name']} (ID: {input_device})")
    except Exception as e:
        print(f"DEBUG: Błąd detekcji domyślnego mikrofonu: {e}. Próba wyszukania Analog...")
        try:
            devices = sd.query_devices()
            for i, d in enumerate(devices):
                if 'Analog' in d['name'] and d['max_input_channels'] > 0:
                    input_device = i
                    print(f"DEBUG: Wybrano mikrofon sprzętowy Analog: {d['name']} (ID: {i})")
                    break
        except Exception as e2:
            print(f"DEBUG: Krytyczny błąd audio: {e2}")
        
    print(f"Urządzenie: {device.name} ({device.path})")
    print(f"Nasłuchuję klawisza: {key_code} (F3)")

    # Uruchomienie nakładki graficznej
    ui_pipe_parent, ui_pipe_child = multiprocessing.Pipe()
    
    def start_ui():
        p = multiprocessing.Process(target=run_overlay_process, args=(ui_pipe_child,))
        p.start()
        return p

    # Dajemy systemowi czas na załadowanie GUI
    time.sleep(3)
    ui_process = start_ui()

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
    ui_dev_ref = [None]
    try:
        ui_dev_ref[0] = uinput.UInput(cap, name='AzureSTT-Injector')
    except PermissionError:
        print("Brak uprawnień do /dev/uinput. Tekst zostanie tylko skopiowany do schowka.")
        ui_dev_ref[0] = None

    recording = False
    stop_audio_event = threading.Event()
    audio_thread = None

    settings_key_code = config.get('settings_key_code')
    print(f"Nasłuchuję klawisza Settings: {settings_key_code} (F4)")
    
    # Start sleep/wake monitor to release clipboard after system resume
    start_sleep_monitor(ui_dev_ref, cap)
    
    print("Gotowy. Aplikacja działa w tle.")

    try:
        # Pętla bez grab() - całkowita przezroczystość
        for event in device.read_loop():
            # Sprawdzenie czy nakładka żyje (przydatne przy starcie systemu)
            if not ui_process.is_alive():
                print("DEBUG: Nakładka UI nie żyje. Próba restartu...")
                ui_process = start_ui()

            if event.type == ecodes.EV_KEY:
                # Obsługa klawisza STT (F3)
                if event.code == key_code:
                    if event.value == 1: # Wciśnięcie
                        if not recording:
                            print("Start Nagrywania...")
                            recording = True
                            
                            # Reload config to pick up language changes
                            config = load_config()
                            
                            azure_w = AzureWorker(
                                os.getenv('AZURE_SPEECH_KEY', config.get('azure_key')), 
                                os.getenv('AZURE_SPEECH_REGION', config.get('azure_region')), 
                                config['language']
                            )
                            
                            stop_audio_event.clear()
                            audio_thread = threading.Thread(target=audio_capture_loop, args=(azure_w, stop_audio_event, input_device, ui_pipe_parent), daemon=True)
                            audio_thread.start()

                    elif event.value == 0: # Puszczenie
                        if recording:
                            print("Stop Nagrywania...")
                            recording = False
                            
                            stop_audio_event.set()
                            if audio_thread:
                                audio_thread.join(timeout=10)
                                if audio_thread.is_alive():
                                    print("OSTRZEŻENIE: Wątek audio nie zakończył się w czasie. Kontynuuję.")
                            
                            try:
                                recognized = azure_w.stop_and_get_text()
                            except Exception as e:
                                print(f"BŁĄD: Azure stop_and_get_text: {e}")
                                recognized = ""
                                ui_pipe_parent.send("HIDE")
                            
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
                                saved_clipboard = inject_text(final_text)
                                
                                if ui_dev_ref[0]:
                                    use_terminal_shortcut = is_terminal_window()
                                    time.sleep(0.1)
                                    ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1)
                                    if use_terminal_shortcut:
                                        ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1)
                                    ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_V, 1)
                                    ui_dev_ref[0].syn()
                                    time.sleep(0.05)
                                    ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_V, 0)
                                    if use_terminal_shortcut:
                                        ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0)
                                    ui_dev_ref[0].write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)
                                    ui_dev_ref[0].syn()
                                    
                                    # Restore original clipboard after paste completes
                                    time.sleep(0.3)
                                    if saved_clipboard is not None:
                                        set_clipboard(saved_clipboard)
                                        print("DEBUG: Przywrócono oryginalny schowek.")
                                    # If saved_clipboard was None, clipboard was empty before - leave our text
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
        release_clipboard()  # Release clipboard ownership before exit
        ui_pipe_parent.send("EXIT")
        ui_process.join()
        if ui_dev_ref[0]:
            ui_dev_ref[0].close()

if __name__ == "__main__":
    main()
