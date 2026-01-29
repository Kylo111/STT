from PyQt6.QtWidgets import QApplication, QWidget, QLabel
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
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

def run_overlay_process(pipe_conn):
    """
    Independent process for UI. 
    Reads boolean from pipe: True=Show, False=Hide
    """
    import sys
    app = QApplication(sys.argv)
    overlay = RecordOverlay()
    
    # Check pipe periodically
    timer = QTimer()
    def check_pipe():
        if pipe_conn.poll():
            msg = pipe_conn.recv()
            if msg == "SHOW":
                overlay.show()
            elif msg == "HIDE":
                overlay.hide()
            elif msg == "EXIT":
                app.quit()
    
    timer.timeout.connect(check_pipe)
    timer.start(100) # Check every 100ms
    
    sys.exit(app.exec())
