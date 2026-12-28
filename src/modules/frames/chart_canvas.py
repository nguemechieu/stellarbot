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
    """Interactive price/volume terminal using only validated local observations."""

    def __init__(self, frame=None, mode="candle", parent=None):
        super().__init__(parent)
        self.mode = mode
        self.market = ""
        self.show_indicators = True
        self.show_volume = True
        self.rows = []
        self.visible_count = 0
        self.offset = 0
        self.cursor = None
        self.drag_origin = None
        self.setMouseTracking(True)
        self.setMinimumSize(360, 280)
        self.set_frame(frame)

    def set_frame(self, frame):
        previous_count = self.visible_count
        was_zoomed = 0 < previous_count < len(self.rows) or self.offset > 0
        original = ohlc_rows(frame)
        self.rows = transformed_rows(original, self.mode)[-500:]
        self.overlays = []
        if self.mode == "candle" and original:
            closes = pd.Series([r[3] for r in original], dtype=float)
            self.overlays = [(closes.ewm(span=20).mean().tolist()[-500:], "#EAB96C"),
                             (closes.rolling(50).mean().tolist()[-500:], "#78D3E9")]
        data = pd.DataFrame(frame).copy()
        data.columns = [str(c).lower() for c in data.columns]
        self.dates = []
        self.volumes = []
        # Renko bricks have no one-to-one candle timestamp or volume.
        if self.mode != "renko" and len(original) == len(data):
            if isinstance(data.index, pd.DatetimeIndex):
                self.dates = list(data.index[-500:])
            if "volume" in data:
                values = pd.to_numeric(data["volume"], errors="coerce").tolist()[-500:]
                if all(isfinite(v) and v >= 0 for v in values):
                    self.volumes = values
        self.visible_count = min(previous_count, len(self.rows)) if was_zoomed else len(self.rows)
        self.offset = min(self.offset, max(0, len(self.rows)-self.visible_count))
        self.update()

    def reset_view(self):
        self.visible_count = len(self.rows)
        self.offset = 0
        self.update()

    def zoom(self, factor):
        if self.rows:
            self.visible_count = max(min(10, len(self.rows)), min(len(self.rows), int(self.visible_count*factor)))
            self.offset = min(self.offset, len(self.rows)-self.visible_count)
            self.update()

    def wheelEvent(self, event):
        self.zoom(.8 if event.angleDelta().y() > 0 else 1.25)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = (event.position().x(), self.offset)

    def mouseReleaseEvent(self, event):
        self.drag_origin = None

    def mouseMoveEvent(self, event):
        self.cursor = event.position()
        if self.drag_origin is not None:
            x, initial = self.drag_origin
            step = max(1, (self.width()-100)/max(1,self.visible_count))
            self.offset = max(0, min(len(self.rows)-self.visible_count,
                                     initial+round((self.cursor.x()-x)/step)))
        self.update()

    def leaveEvent(self, event):
        self.cursor = None
        self.drag_origin = None
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101820"))
        muted = QColor("#A9BCC9")
        grid = QColor("#243745")
        up, down = QColor("#45D8AE"), QColor("#F07878")
        painter.setPen(muted)
        painter.drawText(12, 20, (self.market+"  ·  " if self.market else "")+self.mode.upper()+"  ·  Completed data")
        end = len(self.rows)-self.offset
        start = max(0,end-self.visible_count)
        rows = self.rows[start:end]
        if not rows:
            painter.drawText(self.rect(), Qt.AlignCenter, "No validated chart data available")
            painter.end()
            return
        volumes = self.volumes[start:end] if self.show_volume else []
        volume_height = max(46, self.height()*.18) if volumes else 0
        rect = QRectF(12, 48, max(1,self.width()-110), max(1,self.height()-86-volume_height))
        volume_rect = QRectF(rect.left(), rect.bottom()+8, rect.width(), max(1,volume_height-8))
        low, high = min(r[2] for r in rows), max(r[1] for r in rows)
        pad = max((high-low)*.07, high*1e-8)
        low, high = low-pad, high+pad
        span = high-low
        y = lambda p: rect.bottom() - (p-low)/span*rect.height()
        step = rect.width()/len(rows)
        x_at = lambda i: rect.left()+step*(i+.5)
        for i in range(6):
            v = low + span*i/5
            painter.setPen(grid)
            painter.drawLine(QPointF(rect.left(),y(v)),QPointF(rect.right(),y(v)))
            painter.setPen(muted)
            painter.drawText(QPointF(rect.right()+7,y(v)+4),f"{v:.7g}")
        previous_tick_right = -1
        for i in sorted({round(j*(len(rows)-1)/4) for j in range(5)}):
            x = x_at(i)
            painter.setPen(grid)
            painter.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()+volume_height))
            painter.setPen(muted)
            tick = self.dates[start+i].strftime("%m/%d %H:%M") if self.dates else str(start+i+1)
            tick_x = min(max(rect.left(), x-35), rect.right()-70)
            # Adjacent ticks on very narrow charts or tiny data sets must not overlap.
            if tick_x >= previous_tick_right:
                painter.drawText(QRectF(tick_x,self.height()-23,72,18),Qt.AlignCenter,tick)
                previous_tick_right = tick_x+74
        painter.save()
        painter.setClipRect(rect)
        path = QPainterPath()
        for i,(o,h,l,c) in enumerate(rows):
            x = x_at(i)
            col = up if c>=o else down
            painter.setPen(QPen(col,1.4))
            if self.mode=="line":
                (path.moveTo if i==0 else path.lineTo)(x,y(c))
                continue
            painter.drawLine(QPointF(x,y(l)),QPointF(x,y(h)))
            w = max(1,min(9,step*.34))
            if self.mode=="bar":
                painter.drawLine(QPointF(x-w,y(o)),QPointF(x,y(o)))
                painter.drawLine(QPointF(x,y(c)),QPointF(x+w,y(c)))
            else:
                painter.fillRect(QRectF(x-w,min(y(o),y(c)),2*w,max(1,abs(y(c)-y(o)))),col)
        if self.mode=="line":
            painter.setPen(QPen(up,2))
            painter.drawPath(path)
        if self.show_indicators:
            for values, color in self.overlays:
                overlay = QPainterPath()
                started = False
                for i, value in enumerate(values[start:end]):
                    if not isfinite(value):
                        started = False
                        continue
                    (overlay.lineTo if started else overlay.moveTo)(x_at(i), y(value))
                    started = True
                painter.setPen(QPen(QColor(color),1.3))
                painter.drawPath(overlay)
        painter.restore()
        if volumes:
            top = max(volumes) or 1
            painter.setPen(grid)
            painter.drawLine(volume_rect.topLeft(),volume_rect.topRight())
            for i,value in enumerate(volumes):
                height = value/top*volume_rect.height()
                col = QColor(up if rows[i][3]>=rows[i][0] else down)
                col.setAlpha(115)
                width = max(1,min(16,step*.68))
                painter.fillRect(QRectF(x_at(i)-width/2,volume_rect.bottom()-height,width,height),col)
            painter.setPen(muted)
            painter.drawText(QPointF(rect.right()+7,volume_rect.top()+12),"Volume")
        latest = rows[-1][3]
        price_color = up if rows[-1][3]>=rows[-1][0] else down
        marker_y = y(latest)
        painter.setPen(QPen(price_color,1,Qt.DashLine))
        painter.drawLine(QPointF(rect.left(),marker_y),QPointF(rect.right(),marker_y))
        marker = QRectF(rect.right()+2,marker_y-9,94,18)
        painter.fillRect(marker,price_color)
        painter.setPen(QColor("#101820"))
        painter.drawText(marker,Qt.AlignCenter,f"{latest:.7g}")
        selected = len(rows)-1
        if self.cursor is not None and rect.contains(self.cursor):
            selected = max(0,min(len(rows)-1,int((self.cursor.x()-rect.left())/step)))
            x = x_at(selected)
            cy = self.cursor.y()
            painter.setPen(QPen(muted,1,Qt.DashLine))
            painter.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()+volume_height))
            painter.drawLine(QPointF(rect.left(),cy),QPointF(rect.right(),cy))
            price = high-(cy-rect.top())/rect.height()*span
            painter.fillRect(QRectF(rect.right()+2,cy-9,94,18),QColor("#41596A"))
            painter.setPen(QColor("#F3F7FA"))
            painter.drawText(QRectF(rect.right()+2,cy-9,94,18),Qt.AlignCenter,f"{price:.7g}")
        o,h,l,c = rows[selected]
        painter.setPen(up if c>=o else down)
        summary = f"O {o:.6g}   H {h:.6g}   L {l:.6g}   C {c:.6g}"
        painter.drawText(QRectF(12,24,self.width()-24,20),Qt.AlignLeft,summary)
        if self.dates and self.width() >= 700:
            painter.setPen(muted)
            painter.drawText(QRectF(self.width()-205,24,195,20),Qt.AlignRight,self.dates[start+selected].strftime("%Y-%m-%d %H:%M UTC"))
        if self.mode == "candle" and self.show_indicators and self.width() >= 620:
            painter.setPen(QColor("#EAB96C"))
            painter.drawText(self.width()-172,20,"EMA 20")
            painter.setPen(QColor("#78D3E9"))
            painter.drawText(self.width()-90,20,"SMA 50")
        painter.end()

    def save_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Chart", "", "PNG (*.png)")
        if path:
            return self.grab().save(path, "PNG")
        return False
