"""Qt-native chart painting for the existing chart frames; no image toolkit."""
from math import isfinite

import pandas as pd
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFileDialog, QWidget


def ohlc_rows(frame):
    data = pd.DataFrame(frame).copy()
    data.columns = [str(c).lower() for c in data.columns]
    if not {"open", "high", "low", "close"} <= set(data.columns):
        return []
    rows = []
    for values in data[["open", "high", "low", "close"]].itertuples(index=False, name=None):
        try:
            o, h, l, c = map(float, values)
        except (TypeError, ValueError):
            return []
        if not all(isfinite(x) and x > 0 for x in (o, h, l, c)) or l > min(o, c) or h < max(o, c):
            return []
        rows.append((o, h, l, c))
    return rows


def transformed_rows(rows, mode):
    if mode == "heikin-ashi":
        result = []
        for o, h, l, c in rows:
            close = (o+h+l+c)/4
            op = (result[-1][0]+result[-1][3])/2 if result else (o+c)/2
            result.append((op,max(h,op,close),min(l,op,close),close))
        return result
    if mode == "renko":
        if len(rows) < 15:
            return []
        # Fixed ATR(14) seeded from completed supplied observations.
        tr = [max(r[1]-r[2], abs(r[1]-rows[i-1][3]), abs(r[2]-rows[i-1][3]))
              for i,r in enumerate(rows) if i]
        brick = sum(tr[:14])/14
        if brick <= 0:
            return []
        anchor = rows[14][3]
        out = []
        for row in rows[15:]:
            while abs(row[3]-anchor) >= brick and len(out) < 500:
                end = anchor + (brick if row[3] > anchor else -brick)
                out.append((anchor, max(anchor,end), min(anchor,end), end))
                anchor = end
        return out
    return rows


class MarketCanvas(QWidget):
    def __init__(self, frame=None, mode="candle", parent=None):
        super().__init__(parent)
        self.mode = mode
        self.setMinimumSize(360, 280)
        self.set_frame(frame)

    def set_frame(self, frame):
        original = ohlc_rows(frame)
        self.rows = transformed_rows(original, self.mode)[-500:]
        self.overlays = []
        if self.mode == "candle" and original:
            closes = pd.Series([r[3] for r in original], dtype=float)
            self.overlays = [(closes.ewm(span=20).mean().tolist()[-500:], "#EAB96C"),
                             (closes.rolling(50).mean().tolist()[-500:], "#78D3E9")]
        data = pd.DataFrame(frame)
        self.date_labels = []
        if not data.empty and isinstance(data.index, pd.DatetimeIndex):
            self.date_labels = [str(data.index[0]), str(data.index[-1])]
        self.visible_count = len(self.rows)
        self.update()

    def zoom(self, factor):
        if self.rows:
            self.visible_count = max(min(10, len(self.rows)), min(len(self.rows), int(self.visible_count*factor)))
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101820"))
        painter.setPen(QColor("#B0BEC5"))
        painter.drawText(12, 20, self.mode.upper() + " · completed observations / no execution")
        rows = self.rows[-self.visible_count:]
        if not rows:
            painter.drawText(self.rect(), Qt.AlignCenter, "No validated chart data available")
            painter.end()
            return
        rect = QRectF(12, 34, max(1,self.width()-86), max(1,self.height()-64))
        low, high = min(r[2] for r in rows), max(r[1] for r in rows)
        span = max(high-low, high*1e-8)
        y = lambda p: rect.bottom() - (p-low)/span*rect.height()
        step = rect.width()/len(rows)
        for i in range(5):
            v = low + span*i/4
            painter.setPen(QColor("#314151"))
            painter.drawLine(QPointF(rect.left(),y(v)),QPointF(rect.right(),y(v)))
            painter.setPen(QColor("#B0BEC5"))
            painter.drawText(QPointF(rect.right()+4,y(v)+4),f"{v:.5g}")
        path = QPainterPath()
        for i,(o,h,l,c) in enumerate(rows):
            x = rect.left()+step*(i+.5)
            col = QColor("#45D8AE" if c>=o else "#F07878")
            painter.setPen(QPen(col,1.4))
            if self.mode=="line":
                (path.moveTo if i==0 else path.lineTo)(x,y(c))
                continue
            painter.drawLine(QPointF(x,y(l)),QPointF(x,y(h)))
            w = max(1,min(8,step*.32))
            if self.mode=="bar":
                painter.drawLine(QPointF(x-w,y(o)),QPointF(x,y(o)))
                painter.drawLine(QPointF(x,y(c)),QPointF(x+w,y(c)))
            else:
                painter.fillRect(QRectF(x-w,min(y(o),y(c)),2*w,max(1,abs(y(c)-y(o)))),col)
        for values, color in self.overlays:
            overlay = QPainterPath()
            started = False
            for i, value in enumerate(values[-len(rows):]):
                if not isfinite(value):
                    started = False
                    continue
                x = rect.left()+step*(i+.5)
                (overlay.lineTo if started else overlay.moveTo)(x, y(value))
                started = True
            painter.setPen(QPen(QColor(color),1.3))
            painter.drawPath(overlay)
        if self.mode == "candle":
            painter.setPen(QColor("#EAB96C"))
            painter.drawText(12,self.height()-8,"EMA 20")
            painter.setPen(QColor("#78D3E9"))
            painter.drawText(80,self.height()-8,"SMA 50")
        if self.date_labels:
            painter.setPen(QColor("#B0BEC5"))
            painter.drawText(QRectF(12, self.height()-33, max(1,self.width()-28), 18), Qt.AlignRight, self.date_labels[-1][:16] + " UTC")
        if self.mode=="line":
            painter.setPen(QPen(QColor("#45D8AE"),2))
            painter.drawPath(path)
        painter.end()

    def save_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Chart", "", "PNG (*.png)")
        if path:
            return self.grab().save(path, "PNG")
        return False

