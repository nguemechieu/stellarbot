"""Original StellarBot vector identity and desktop palette (no image assets required)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def brand_icon() -> QIcon:
    """Render crisp icon pixmaps at native desktop sizes."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 64, size / 64)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#10263D"))
        painter.drawRoundedRect(QRectF(1, 1, 62, 62), 15, 15)
        # A stepped market signal crosses the orbital diamond; not the Stellar trademark.
        orbit = QPainterPath(QPointF(32, 10))
        for x, y in ((53, 22), (53, 42), (32, 54), (11, 42), (11, 22), (32, 10)):
            orbit.lineTo(x, y)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#507794"), 2.0))
        painter.drawPath(orbit)
        signal = QPainterPath(QPointF(15, 39))
        for x, y in ((24, 30), (32, 36), (43, 21), (50, 21)):
            signal.lineTo(x, y)
        painter.setPen(QPen(QColor("#69E8D1"), 4.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(signal)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F5FBFF"))
        painter.drawEllipse(QPointF(50, 21), 3, 3)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


DESKTOP_STYLE = """
QMainWindow, QWidget#canvas { background: #0D1725; color: #EAF2FA; }
QWidget { font-size: 14px; color: #EAF2FA; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#sectionTitle { font-size: 18px; font-weight: 700; }
QLabel#muted { color: #B7C8DA; }
QLabel#eyebrow { color: #80EBD8; font-size: 12px; font-weight: 700; }
QLabel#metric { font-size: 22px; font-weight: 700; }
QFrame#card { background: #142337; border: 1px solid #31465D; border-radius: 12px; }
QLabel#status { background: #102C3A; color: #D6F7F1; padding: 10px;
    border-radius: 8px; border: 1px solid #3F756F; }
QLabel#status[state="error"] { background: #392434; color: #FFD9E1; border-color: #AD6578; }
QLineEdit, QComboBox, QDateTimeEdit, QPlainTextEdit { background: #0D1929; border: 1px solid #536B86; border-radius: 6px;
    padding: 8px 10px; min-height: 20px; selection-background-color: #295D7D; }
QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QPlainTextEdit:focus, QPushButton:focus { border: 2px solid #89E9D7; }
QComboBox QAbstractItemView { background: #142337; color: #EAF2FA;
    selection-background-color: #295D7D; border: 1px solid #536B86; }
QPushButton { color: #092431; background: #69E8D1; border: 1px solid #69E8D1;
    border-radius: 7px; padding: 9px 15px; font-weight: 700; }
QPushButton:hover { background: #A0F5E5; }
QPushButton:disabled { background: #2B4353; border-color: #536B86; color: #C1CBD6; }
QTableWidget { background: #101D2D; alternate-background-color: #182940;
    border: 1px solid #31465D; border-radius: 6px; gridline-color: #31465D;
    selection-background-color: #295D7D; selection-color: #FFFFFF; }
QHeaderView::section { background: #23374E; color: #FFFFFF;
    border: 0; border-bottom: 1px solid #536B86; padding: 9px; font-weight: 600; }
QProgressBar { background: #182940; border: 1px solid #536B86; border-radius: 6px; }
QProgressBar::chunk { background: #69E8D1; }
QTabWidget::pane { border: 1px solid #31465D; background: #101D2D; }
QTabBar::tab { background: #182940; color: #EAF2FA; padding: 8px 16px; }
QTabBar::tab:selected { background: #295D7D; color: #EAF2FA; }
QScrollArea { border: none; background: #0D1725; }
QScrollBar { background: #192B40; }
QScrollBar::handle { background: #536B86; min-width: 18px; min-height: 18px; border-radius: 4px; }
"""
