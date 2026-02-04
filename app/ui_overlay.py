from PyQt6.QtWidgets import QApplication, QWidget, QLabel
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QThread
from PyQt6.QtGui import QFont

class OverlaySignal(QObject):
    show_signal = pyqtSignal()
    hide_signal = pyqtSignal()

class RecordOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.initUI()
        self.initWindow()

    def initWindow(self):
        # Flags for Wayland/Overlay
        # Tool: bypasses taskbar (usually)
        # WindowStaysOnTopHint: try to keep on top
        # FramelessWindowHint: no decoration
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        
        # Position: Top Left
        self.setGeometry(10, 10, 200, 60)

    def initUI(self):
        self.label = QLabel(" 🔴 Nagrywanie... ", self)
        self.label.setStyleSheet("""
            background-color: rgba(20, 20, 20, 200);
            color: white;
            border-radius: 10px;
            padding: 10px;
            font-weight: bold;
        """)
        self.label.setFont(QFont('Arial', 14))
        self.label.adjustSize()
        self.resize(self.label.width(), self.label.height())

    def update_status(self, recording):
        if recording:
            self.show()
        else:
            self.hide()

    def adjust_size_custom(self):
        self.label.adjustSize()
        self.resize(self.label.width(), self.label.height())

class PipeReader(QThread):
    msg_received = pyqtSignal(str)

    def __init__(self, pipe_conn):
        super().__init__()
        self.pipe_conn = pipe_conn
        self.running = True

    def run(self):
        while self.running:
            try:
                if self.pipe_conn.poll(0.5): # Wait for data with timeout to check running flag
                    msg = self.pipe_conn.recv()
                    self.msg_received.emit(msg)
            except EOFError:
                break
            except Exception:
                break

def run_overlay_process(pipe_conn):
    """
    Independent process for UI. 
    Reads boolean from pipe: True=Show, False=Hide
    """
    import sys
    app = QApplication(sys.argv)
    overlay = RecordOverlay()
    
    def handle_message(msg):
        if msg == "SHOW":
            overlay.label.setText(" 🔴 Nagrywanie... ")
            overlay.label.setStyleSheet("""
                background-color: rgba(200, 20, 20, 200);
                color: white;
                border-radius: 10px;
                padding: 10px;
                font-weight: bold;
            """)
            overlay.adjust_size_custom()
            overlay.show()
        elif msg == "PROCESSING":
            overlay.label.setText(" ⏳ Przetwarzanie AI... ")
            overlay.label.setStyleSheet("""
                background-color: rgba(20, 100, 200, 200);
                color: white;
                border-radius: 10px;
                padding: 10px;
                font-weight: bold;
            """)
            overlay.adjust_size_custom()
            overlay.show()
        elif msg == "HIDE":
            overlay.hide()
        elif msg == "EXIT":
            app.quit()

    reader = PipeReader(pipe_conn)
    reader.msg_received.connect(handle_message)
    reader.start()
    
    sys.exit(app.exec())
