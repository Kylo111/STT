#!/bin/bash

# Navigate to the script's directory
cd "$(dirname "$0")"

# Check if venv exists and is functional
VENV_OK=1

if [ ! -d "venv" ]; then
    VENV_OK=0
else
    # Try to import a key library to verify the python version matches and libs are intact
    if ! ./venv/bin/python -c "import PyQt6, sounddevice, evdev, dotenv" 2>/dev/null; then
        VENV_OK=0
    fi
fi

if [ $VENV_OK -eq 0 ]; then
    echo "Virtual environment is missing or broken. Recreating..."
    rm -rf venv
    python3 -m venv venv
    ./venv/bin/pip install --upgrade pip
    ./venv/bin/pip install azure-cognitiveservices-speech evdev PyQt6 sounddevice numpy python-dotenv openai google-generativeai requests
fi

exec ./venv/bin/python main.py
