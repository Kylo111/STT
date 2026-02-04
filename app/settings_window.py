import sys
import json
import os
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, 
                             QLabel, QLineEdit, QComboBox, QPushButton, 
                             QTextEdit, QRadioButton, QButtonGroup, QScrollArea, QFrame, QMessageBox)
from PyQt6.QtCore import Qt
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add current dir to sys.path to ensure we can import local modules
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from llm_handler import LLMHandler

CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app_config.json")

class SettingsWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.llm_handler = LLMHandler()
        self.initUI()
        self.load_config()

    def initUI(self):
        self.setWindowTitle("Ustawienia STT & LLM")
        self.setGeometry(100, 100, 500, 600)
        
        layout = QVBoxLayout()
        
        # --- Info ---
        info_label = QLabel("Klucze API są ładowane z pliku .env")
        info_label.setStyleSheet("color: #666; font-style: italic;")
        layout.addWidget(info_label)

        # --- Provider Selection ---
        layout.addWidget(QLabel("Dostawca LLM:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["openrouter", "google"])
        layout.addWidget(self.provider_combo)
        
        # --- Models ---
        layout.addWidget(QLabel("Model:"))
        hbox_models = QHBoxLayout()
        self.btn_load_models = QPushButton("Pobierz listę modeli")
        self.btn_load_models.clicked.connect(self.load_models)
        hbox_models.addWidget(self.btn_load_models)
        
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True) 
        hbox_models.addWidget(self.model_combo, 1)
        layout.addLayout(hbox_models)

        # --- System Prompts ---
        layout.addWidget(QLabel("Prompty Systemowe:"))
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        
        self.prompt_group = QButtonGroup()
        self.prompt_widgets = []
        
        # Option for "No Prompt"
        no_prompt_rb = QRadioButton("0. Brak Promptu (Tylko transkrypcja)")
        no_prompt_rb.setChecked(True)
        self.prompt_group.addButton(no_prompt_rb, -1)
        scroll_layout.addWidget(no_prompt_rb)

        for i in range(5):
            frame = QFrame()
            frame.setFrameShape(QFrame.Shape.StyledPanel)
            f_layout = QVBoxLayout(frame)
            f_layout.setContentsMargins(5,5,5,5)
            
            rb = QRadioButton(f"Prompt #{i+1}")
            self.prompt_group.addButton(rb, i)
            f_layout.addWidget(rb)
            
            text_edit = QTextEdit()
            text_edit.setPlaceholderText(f"Wpisz instrukcję dla modelu...")
            text_edit.setMaximumHeight(80)
            f_layout.addWidget(text_edit)
            
            self.prompt_widgets.append(text_edit)
            scroll_layout.addWidget(frame)

        scroll.setWidget(scroll_content)
        layout.addWidget(scroll)

        # --- Buttons ---
        btn_box = QHBoxLayout()
        btn_save = QPushButton("Zapisz i Zamknij")
        btn_save.clicked.connect(self.save_config)
        btn_cancel = QPushButton("Anuluj")
        btn_cancel.clicked.connect(self.close)
        
        btn_box.addWidget(btn_save)
        btn_box.addWidget(btn_cancel)
        layout.addLayout(btn_box)

        self.setLayout(layout)

        # Connect signals
        self.provider_combo.currentIndexChanged.connect(self.on_provider_changed)

    def on_provider_changed(self, index):
        pass

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
             return

        try:
            with open(CONFIG_FILE, 'r') as f:
                config = json.load(f)
                
            self.provider_combo.setCurrentText(config.get('llm_provider', 'openrouter'))
            
            selected_model = config.get('selected_model', '')
            if selected_model:
                self.model_combo.addItem(selected_model)
                self.model_combo.setCurrentText(selected_model)
            
            prompts = config.get('system_prompts', [""]*5)
            for i, p_text in enumerate(prompts):
                if i < len(self.prompt_widgets):
                    self.prompt_widgets[i].setPlainText(p_text)
            
            active_index = config.get('active_prompt_index', -1)
            btn = self.prompt_group.button(active_index)
            if btn:
                btn.setChecked(True)
            else:
                self.prompt_group.button(-1).setChecked(True)
                
        except Exception as e:
            print(f"Error loading config: {e}")

    def save_config(self):
        config = {}
        if os.path.exists(CONFIG_FILE):
             with open(CONFIG_FILE, 'r') as f:
                 config = json.load(f)

        config['llm_provider'] = self.provider_combo.currentText()
        config['selected_model'] = self.model_combo.currentText()
        
        prompts = [w.toPlainText() for w in self.prompt_widgets]
        config['system_prompts'] = prompts
        
        config['active_prompt_index'] = self.prompt_group.checkedId()
        
        # Ensure F4 key is there (should have been set by find_f4.py, but just in case)
        if 'settings_key_code' not in config:
             # Default fallback? No, don't touch if not knowing.
             pass

        with open(CONFIG_FILE, 'w') as f:
            json.dump(config, f, indent=4)
        
        print("Ustawienia zapisane.")
        self.close()

    def get_current_api_key(self):
        provider = self.provider_combo.currentText()
        if provider == 'openrouter':
            return os.getenv('OPENROUTER_API_KEY')
        elif provider == 'google':
            return os.getenv('GOOGLE_API_KEY')
        return ""

    def load_models(self):
        provider = self.provider_combo.currentText()
        api_key = self.get_current_api_key()
        
        if not api_key:
            QMessageBox.warning(self, "Brak Klucza", f"Podaj klucz API dla {provider} przed pobraniem modeli.")
            return

        self.model_combo.clear()
        self.model_combo.addItem("Pobieranie...")
        QApplication.processEvents()
        
        models = self.llm_handler.fetch_models(provider, api_key)
        
        self.model_combo.clear()
        if not models or str(models[0]).startswith("Error"):
             QMessageBox.critical(self, "Błąd", f"Nie udało się pobrać modeli:\n{models[0] if models else 'Unknown'}")
        else:
            self.model_combo.addItems(models)
            QMessageBox.information(self, "Sukces", f"Pobrano {len(models)} modeli.")

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = SettingsWindow()
    window.show()
    sys.exit(app.exec())
