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
from audio_handler import GeminiSTTWorker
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
        original_clipboard = get_clipboard_content()
        set_clipboard(text.encode('utf-8'))
        return original_clipboard
    except Exception as e:
        print(f"BŁĄD: Problem z ustawienia schowka: {e}")
        return None

def _kill_all_stale_wl_copy():
    """Kill ALL wl-copy processes system-wide safely."""
    try:
        result = subprocess.run(['killall', '-q', 'wl-copy'], 
                              capture_output=True, timeout=3)
        if result.returncode == 0:
            print("DEBUG: Zabito stare procesy wl-copy.")
    except Exception as e:
        print(f"DEBUG: Błąd killall wl-copy: {e}")

def start_sleep_monitor(ui_dev_ref=None, cap=None):
    """Monitor system sleep/wake via gdbus."""
    saved_clipboard_data = [None]
    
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
                        print("DEBUG: System idzie spać. Zapisuję schowek...")
                        saved_clipboard_data[0] = get_clipboard_content()
                        if saved_clipboard_data[0]:
                            print(f"DEBUG: Schowek zapisany ({len(saved_clipboard_data[0])} bajtów).")
                        else:
                            print("DEBUG: Schowek pusty, nic do zapisania.")
                            
                        if ui_dev_ref and ui_dev_ref[0]:
                            try:
                                ui_dev_ref[0].close()
                                ui_dev_ref[0] = None
                                print("DEBUG: Wirtualna klawiatura uinput zamknięta przed snem.")
                            except Exception as e:
                                print(f"DEBUG: Błąd przy zamykaniu uinput: {e}")
                    
                    elif 'false' in line.lower():
                        print("DEBUG: System wznowiony z uśpienia. Naprawianie schowka...")
                        time.sleep(1)
                        _kill_all_stale_wl_copy()
                        
                        with _wl_copy_lock:
                            global _wl_copy_proc
                            _wl_copy_proc = None
                        
                        time.sleep(0.5)
                        
                        if saved_clipboard_data[0]:
                            print("DEBUG: Przywracanie schowka...")
                            set_clipboard(saved_clipboard_data[0])
                            print("DEBUG: Schowek przywrócony po przebudzeniu.")
                        else:
                            print("DEBUG: Brak zapisanych danych schowka do przywrócenia.")
                            
                        if ui_dev_ref and cap and ui_dev_ref[0] is None:
                            try:
                                ui_dev_ref[0] = uinput.UInput(cap, name='AzureSTT-Injector')
                                print("DEBUG: Wirtualna klawiatura uinput odtworzona po przebudzeniu.")
                            except Exception as e:
                                print(f"OSTRZEŻENIE: Nie udało się odtworzyć uinput: {e}")
                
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
        worker.start()
        with sd.InputStream(device=device_id, samplerate=16000, channels=1, dtype='int16', callback=callback):
            if ui_pipe:
                ui_pipe.send("SHOW")
                
            while not stop_event.is_set():
                sd.sleep(100)
    except Exception as e:
        print(f"Audio Error: {e}")
        traceback.print_exc()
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
    
    print(f"Szukanie urządzenia: {device_name}...")
    device_path = find_device_by_name(device_name)
    
    if not device_path:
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

    ui_pipe_parent, ui_pipe_child = multiprocessing.Pipe()
    
    def start_ui():
        p = multiprocessing.Process(target=run_overlay_process, args=(ui_pipe_child,))
        p.start()
        return p

    time.sleep(3)
    ui_process = start_ui()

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
    stt_worker = None

    settings_key_code = config.get('settings_key_code')
    print(f"Nasłuchuję klawisza Settings: {settings_key_code} (F4)")
    settings_process = None
    
    start_sleep_monitor(ui_dev_ref, cap)
    
    print("Gotowy. Aplikacja działa w tle.")

    try:
        for event in device.read_loop():
            if not ui_process.is_alive():
                print("DEBUG: Nakładka UI nie żyje. Próba restartu...")
                ui_process = start_ui()

            if event.type == ecodes.EV_KEY:
                if event.code == key_code:
                    if event.value == 1:
                        if not recording:
                            print("Start Nagrywania...")
                            recording = True
                            
                            config = load_config()
                            active_idx = config.get('active_prompt_index', -1)
                            prompts = config.get('prompts', [])
                            sys_prompt = ""
                            grounding_active = False
                            thinking_active = False
                            thinking_level = ""
                            if active_idx >= 0 and active_idx < len(prompts):
                                p = prompts[active_idx]
                                sys_prompt = p.get('text', '')
                                grounding_active = p.get('grounding', False)
                                thinking_active = p.get('thinking', False)
                                thinking_level = p.get('thinking_level', 'low')
                            
                            stt_worker = GeminiSTTWorker(
                                api_key=os.getenv('GOOGLE_API_KEY'),
                                model=os.getenv('GEMINI_MODEL', 'gemini-2.5-flash'),
                                user_prompt=sys_prompt,
                                grounding_enabled=grounding_active,
                                thinking_enabled=thinking_active,
                                thinking_level=thinking_level
                            )
                            
                            stop_audio_event.clear()
                            audio_thread = threading.Thread(target=audio_capture_loop, args=(stt_worker, stop_audio_event, input_device, ui_pipe_parent), daemon=True)
                            audio_thread.start()

                    elif event.value == 0:
                        if recording:
                            print("Stop Nagrywania...")
                            recording = False
                            stop_audio_event.set()
                            if audio_thread:
                                audio_thread.join(timeout=10)
                                if audio_thread.is_alive():
                                    print("OSTRZEŻENIE: Wątek audio nie zakończył się w czasie. Kontynuuję.")
                            
                            try:
                                recognized = stt_worker.stop_and_get_text()
                            except Exception as e:
                                print(f"BŁĄD: STT stop_and_get_text: {e}")
                                recognized = ""
                            
                            ui_pipe_parent.send("HIDE")
                            
                            if recognized:
                                final_text = recognized
                                saved_clipboard = inject_text(final_text)
                                
                                if ui_dev_ref[0]:
                                    use_terminal_shortcut = is_terminal_window()
                                    time.sleep(0.05)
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
                                    
                                    time.sleep(0.2)
                                    if saved_clipboard is not None:
                                        set_clipboard(saved_clipboard)
                                        print("DEBUG: Przywrócono oryginalny schowek.")
                            else:
                                print("Nie rozpoznano tekstu.")

                elif event.code == settings_key_code:
                    if event.value == 1:
                        # Sprawdź czy okno jest otwarte (przez nas lub zewnętrznie)
                        is_running = False
                        if settings_process and settings_process.poll() is None:
                            is_running = True
                        else:
                            # Spróbuj sprawdzić plik lock
                            if os.path.exists("settings.lock"):
                                try:
                                    with open("settings.lock", 'r') as f:
                                        pid_str = f.read().strip()
                                        if pid_str:
                                            pid = int(pid_str)
                                            # Sprawdź czy proces o tym PID istnieje i jest naszym oknem
                                            os.kill(pid, 0) # Test czy istnieje
                                            is_running = True
                                            # Skonstruuj obiekt "dummy" do zabicia
                                            class MockProc:
                                                def __init__(self, p): self.pid = p
                                                def terminate(self): os.kill(self.pid, signal.SIGTERM)
                                                def kill(self): os.kill(self.pid, signal.SIGKILL)
                                                def wait(self, timeout=None): pass
                                                def poll(self): return None
                                            settings_process = MockProc(pid)
                                except (OSError, ValueError):
                                    pass

                        if not is_running:
                            print("Otwieranie okna ustawień...")
                            settings_process = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), 'app', 'settings_window.py')])
                        else:
                            print("Zamykanie okna ustawień (F4)...")
                            settings_process.terminate()
                            try:
                                if hasattr(settings_process, 'wait'):
                                    settings_process.wait(timeout=0.5)
                                else:
                                    time.sleep(0.3)
                            except:
                                if hasattr(settings_process, 'kill'):
                                    settings_process.kill()
                            settings_process = None

    except KeyboardInterrupt:
        print("Zamykanie...")
    except OSError:
        print("Urządzenie odłączone lub błąd odczytu.")
    finally:
        print("Sprzątanie...")
        release_clipboard()
        ui_pipe_parent.send("EXIT")
        ui_process.join()
        if settings_process and settings_process.poll() is None:
            settings_process.terminate()
        if ui_dev_ref[0]:
            ui_dev_ref[0].close()

if __name__ == "__main__":
    main()
