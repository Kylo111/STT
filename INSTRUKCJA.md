# Instrukcja Obsługi - Azure STT Overlay

Aplikacja pozwala na dyktowanie tekstu przytrzymując klawisz (F3), używając Azure Speech-to-Text.

## Krok 1: Instalacja

1. Otwórz terminal w tym folderze.
2. Uruchom skrypt instalacyjny:
   ```bash
   ./install.sh
   ```
   *Podaj hasło administratora (sudo) gdy zostaniesz poproszony.*
3. **WAŻNE:** Po zakończeniu instalacji **Wyloguj się i Zaloguj ponownie** (lub zrestartuj komputer). Jest to konieczne, aby dodać Twojego użytkownika do grup `input` oraz aktywować reguły `uinput`.

## Krok 2: Konfiguracja Klawisza i Azure

1. Uruchom terminal w folderze aplikacji.
2. Aktywuj środowisko:
   ```bash
   source venv/bin/activate
   ```
3. Uruchom konfigurator:
   ```bash
   python find_device_and_key.py
   ```
4. Postępuj zgodnie z instrukcjami:
   - Wybierz klawiaturę z listy (szukaj "Apple" lub "Keyboard").
   - Naciśnij klawisz, którego chcesz używać (np. F3).
   - Podaj Klucz API Azure i Region.

Plik `app_config.json` zostanie utworzony automatycznie.

## Krok 3: Testowanie
Uruchom aplikację ręcznie, aby sprawdzić czy działa:
```bash
./main.py
```
- Przytrzymaj F3. W lewym górnym rogu powinna pojawić się czerwona kropka/napis "Nagrywanie".
- Powiedz coś do mikrofonu.
- Puść klawisz. Tekst powinien zostać wklejony.

## Krok 4: Autostart (Usługa Systemowa)

Aby aplikacja uruchamiała się sama:

1. Stwórz folder na usługi użytkownika (jeśli nie istnieje):
   ```bash
   mkdir -p ~/.config/systemd/user/
   ```
2. Skopiuj plik usługi:
   ```bash
   cp "azure-stt.service" ~/.config/systemd/user/
   ```
3. Odśwież systemd i włącz usługę:
   ```bash
   systemctl --user daemon-reload
   systemctl --user enable --now azure-stt.service
   ```

Status usługi sprawdzisz komendą:
```bash
systemctl --user status azure-stt.service
```

## Rozwiązywanie problemów

- **Brak wklejania tekstu:** Upewnij się, że masz zainstalowany `wl-clipboard` (instalator to robi).
- **Aplikacja nie widzi klawisza:** Sprawdź czy jesteś w grupie input (`groups $USER`).
- **Wayland/Display Error:** Edytuj plik `azure-stt.service` i sprawdź czy `WAYLAND_DISPLAY` to `wayland-0` (wpisz `echo $WAYLAND_DISPLAY` w terminalu by sprawdzić).
