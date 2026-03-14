#!/bin/bash
set -e

echo "=== Instalacja Zależności dla Azure STT Overlay ==="

# 1. System dependencies
echo "[1/4] Instalowanie pakietów systemowych (wymagane sudo)..."
sudo apt update
sudo apt install -y python3-pip python3-dev python3-venv libasound2-dev wl-clipboard libportaudio2

# 2. Virtual Environment
echo "[2/4] Tworzenie środowiska wirtualnego..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi
source venv/bin/activate

# 3. Python libs
echo "[3/4] Instalowanie bibliotek Python..."
pip install --upgrade pip
pip install azure-cognitiveservices-speech evdev PyQt6 sounddevice numpy python-dotenv openai google-generativeai requests

# 4. User permissions
echo "[4/4] Konfiguracja uprawnień użytkownika..."
changed=0

if groups $USER | grep &>/dev/null '\binput\b'; then
    echo "Użytkownik $USER jest już w grupie 'input'."
else
    echo "Dodawanie użytkownika $USER do grupy 'input' (wymagane dla dostępu do klawiatury)..."
    sudo usermod -a -G input $USER
    changed=1
fi

# uinput group is simpler on some distros, but usually root requires separate udev rule or user in group.
# On Ubuntu, usually 'input' group is enough for reading /dev/input/event*.
# Writing to /dev/uinput often requires group 'input' or 'plugdev' + udev rule.
# Let's add a udev rule to be sure user can write to uinput.
if [ ! -f "/etc/udev/rules.d/99-uinput.rules" ]; then
    echo "Tworzenie reguły udev dla /dev/uinput..."
    echo 'KERNEL=="uinput", MODE="0660", GROUP="input", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/99-uinput.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger
    echo "Reguła udev dodana."
fi

if [ $changed -eq 1 ]; then
    echo "UWAGA: Aby uprawnienia zadziałały, musisz się wylogować i zalogować ponownie!"
fi

echo ""
echo "=== Instalacja Zakończona ==="
echo "Konfigurowanie autostartu..."
mkdir -p ~/.config/systemd/user/
cp azure-stt.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable azure-stt.service

echo "Uruchom teraz 'source venv/bin/activate' a następnie './find_device_and_key.py' aby skonfigurować klawiaturę."
