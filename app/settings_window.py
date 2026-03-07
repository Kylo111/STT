import sys
import json
import os
import fcntl
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout,
                             QLabel, QLineEdit, QPushButton, 
                             QTextEdit, QGridLayout, QCheckBox,
                             QComboBox, QHBoxLayout)
from PyQt6.QtCore import Qt, pyqtSignal
from dotenv import load_dotenv

env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')
load_dotenv(env_path)

CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app_config.json")
LOCK_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.lock")

THINKING_LEVELS = ["minimal", "low", "medium", "high"]

class PromptButton(QPushButton):
    doubleClicked = pyqtSignal(int)

    def __init__(self, index, text, parent=None):
        super().__init__(text, parent)
        self.index = index
        self.setMinimumHeight(100)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit(self.index)
        super().mouseDoubleClickEvent(event)

class EditPromptWindow(QWidget):
    def __init__(self, index, title, prompt_text, grounding, thinking, thinking_level, save_callback):
        super().__init__()
        self.index = index
        self.save_callback = save_callback
        self.setWindowTitle(f"Edycja Prompta #{index + 1}")
        self.setGeometry(150, 150, 400, 400)
        
        layout = QVBoxLayout()
        
        layout.addWidget(QLabel("Opis na przycisku:"))
        self.title_edit = QLineEdit(title)
        layout.addWidget(self.title_edit)
        
        layout.addWidget(QLabel("Instrukcja (Prompt):"))
        self.prompt_edit = QTextEdit(prompt_text)
        layout.addWidget(self.prompt_edit)
        
        self.grounding_cb = QCheckBox("Włącz Google Grounding (Wyszukiwarka)")
        self.grounding_cb.setChecked(grounding)
        layout.addWidget(self.grounding_cb)
        
        # Thinking section
        thinking_row = QHBoxLayout()
        self.thinking_cb = QCheckBox("Thinking")
        self.thinking_cb.setChecked(thinking)
        thinking_row.addWidget(self.thinking_cb)
        
        self.thinking_level_combo = QComboBox()
        self.thinking_level_combo.addItems(THINKING_LEVELS)
        # Set current level from config, default to "low"
        current_level = thinking_level if thinking_level in THINKING_LEVELS else "low"
        self.thinking_level_combo.setCurrentText(current_level)
        self.thinking_level_combo.setEnabled(thinking)
        self.thinking_level_combo.setMinimumWidth(100)
        thinking_row.addWidget(self.thinking_level_combo)
        
        thinking_row.addStretch()
        layout.addLayout(thinking_row)
        
        # Connect checkbox to enable/disable dropdown
        self.thinking_cb.toggled.connect(self.thinking_level_combo.setEnabled)
        
        self.setLayout(layout)

    def closeEvent(self, event):
        self.save_callback(
            self.index,
            self.title_edit.text(),
            self.prompt_edit.toPlainText(),
            self.grounding_cb.isChecked(),
            self.thinking_cb.isChecked(),
            self.thinking_level_combo.currentText()
        )
        event.accept()

class SettingsWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.config = self.load_config()
        self.ensure_config_defaults()
        self.initUI()
        self.update_buttons()

    def ensure_config_defaults(self):
        if 'prompts' not in self.config:
            self.config['prompts'] = [
                {"title": f"Prompt {i+1}", "text": "", "grounding": False, "thinking": False, "thinking_level": "low"} for i in range(4)
            ]
        for p in self.config['prompts']:
            if 'grounding' not in p:
                p['grounding'] = False
            if 'thinking' not in p:
                p['thinking'] = False
            if 'thinking_level' not in p:
                p['thinking_level'] = "low"
        if 'active_prompt_index' not in self.config:
            self.config['active_prompt_index'] = -1

    def initUI(self):
        self.setWindowTitle("Ustawienia STT Gemini")
        self.setGeometry(100, 100, 500, 300)
        
        layout = QVBoxLayout()
        
        info_label = QLabel("Kliknij przycisk, by aktywować dany prompt. Dwuklik: edycja prompta.")
        info_label.setStyleSheet("color: #666; font-style: italic;")
        info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(info_label)

        grid = QGridLayout()
        self.buttons = []
        for i in range(4):
            btn = PromptButton(i, self.config['prompts'][i]['title'])
            btn.clicked.connect(lambda checked, idx=i: self.toggle_prompt(idx))
            btn.doubleClicked.connect(self.open_edit_window)
            self.buttons.append(btn)
            grid.addWidget(btn, i // 2, i % 2)
            
        layout.addLayout(grid)
        self.setLayout(layout)
        self.edit_window = None

    def keyPressEvent(self, event):
        # Zamknij na F4 lub Escape
        if event.key() == Qt.Key.Key_F4 or event.key() == Qt.Key.Key_Escape:
            self.close()
        super().keyPressEvent(event)

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
            return {}
        try:
            with open(CONFIG_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading config: {e}")
            return {}

    def save_config(self):
        try:
            with open(CONFIG_FILE, 'w') as f:
                json.dump(self.config, f, indent=4)
        except Exception as e:
            print(f"Error saving config: {e}")

    def toggle_prompt(self, index):
        if self.config['active_prompt_index'] == index:
            self.config['active_prompt_index'] = -1
        else:
            self.config['active_prompt_index'] = index
        self.save_config()
        self.update_buttons()

    def update_buttons(self):
        active_index = self.config.get('active_prompt_index', -1)
        for i, btn in enumerate(self.buttons):
            title = self.config['prompts'][i]['title']
            badges = []
            if self.config['prompts'][i].get('grounding'):
                badges.append("G")
            if self.config['prompts'][i].get('thinking'):
                level = self.config['prompts'][i].get('thinking_level', 'low')
                badges.append(f"T:{level[0].upper()}")
            if badges:
                title += f" ({', '.join(badges)})"
            btn.setText(title)
            if i == active_index:
                btn.setStyleSheet("background-color: #3b82f6; color: white; font-weight: bold; font-size: 14px; border-radius: 8px;")
            else:
                btn.setStyleSheet("background-color: #f1f5f9; color: black; font-weight: normal; font-size: 14px; border-radius: 8px; border: 1px solid #cbd5e1;")

    def open_edit_window(self, index):
        p = self.config['prompts'][index]
        self.edit_window = EditPromptWindow(
            index,
            p['title'],
            p['text'],
            p.get('grounding', False),
            p.get('thinking', False),
            p.get('thinking_level', 'low'),
            self.save_prompt
        )
        self.edit_window.show()

    def save_prompt(self, index, title, text, grounding, thinking, thinking_level):
        self.config['prompts'][index]['title'] = title
        self.config['prompts'][index]['text'] = text
        self.config['prompts'][index]['grounding'] = grounding
        self.config['prompts'][index]['thinking'] = thinking
        self.config['prompts'][index]['thinking_level'] = thinking_level
        self.save_config()
        self.update_buttons()

if __name__ == '__main__':
    # Lock mechanism to prevent multiple windows
    f = open(LOCK_FILE, 'w')
    try:
        fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.write(str(os.getpid()))
        f.flush()
    except IOError:
        print("Ustawienia są już otwarte.")
        sys.exit(0)

    app = QApplication(sys.argv)
    window = SettingsWindow()
    # Ensure file handle stays open to keep the lock
    window._lock_file = f 
    window.show()
    sys.exit(app.exec())
