"""Presentation-only desktop preferences and safe screen placement."""
import re

from PySide6.QtCore import QRect
from stellarbot_app.brand import DESKTOP_STYLE
from src.modules.frames.workspace_ui import WORKSPACE_STYLE

_LIGHT = {
    "#0D1725":"#F1F5F9", "#EAF2FA":"#172A40", "#F5FBFF":"#142D46",
    "#B7C8DA":"#465D73", "#80EBD8":"#105E58", "#142337":"#FFFFFF",
    "#31465D":"#BBCBDC", "#102C3A":"#E0F4F1", "#D6F7F1":"#134D46",
    "#3F756F":"#87B7B0", "#392434":"#FCE9ED", "#FFD9E1":"#861A35",
    "#AD6578":"#AC6576", "#0D1929":"#FFFFFF", "#536B86":"#879EB4",
    "#295D7D":"#CFE6F5", "#89E9D7":"#287E75", "#092431":"#102E37",
    "#69E8D1":"#85DDCB", "#A0F5E5":"#A7EEE0", "#2B4353":"#DFE7EE",
    "#C1CBD6":"#617188", "#101D2D":"#FFFFFF", "#182940":"#E7EFF6",
    "#FFFFFF":"#132A43", "#23374E":"#DBE6F0", "#192B40":"#DDE6EF",
    "#283D54":"#CAD7E4", "#153A3C":"#DDF3F0", "#3B7470":"#83B3AC",
    "#9DB2C8":"#4B637B", "#C8D8EA":"#263D55", "#829AB3":"#576E83",
    "#20364D":"#DFEAF4", "#ECF4FC":"#1D415D", "#47647E":"#A5BACE",
    "#2E4D69":"#C9DDED", "#849BB3":"#61788E", "#263E56":"#D4DEE9",
    "#BFD1E3":"#29465E", "#20334B":"#E1EAF3", "#CFE5FF":"#274B6D",
}

def desktop_style(appearance):
    source=DESKTOP_STYLE + WORKSPACE_STYLE
    if appearance == "light":
        source=re.sub(r"#[0-9a-fA-F]{6}",lambda m:_LIGHT.get(m[0].upper(),m[0]),source)
    return source + """
QPushButton[emergency="true"] { background:#9F2943; color:#FFFFFF; border:1px solid #BE4960; }
QPushButton[emergency="true"]:hover { background:#B33551; }
QPushButton[emergency="true"]:disabled { background:#526272; color:#FFFFFF; }
"""


def recover_geometry(position, size, areas):
    """Clamp a saved normal rect into the nearest visible display, including negative origins."""
    w,h=size or (1550,850)
    if not areas:
        return QRect(*(position or (100,100)),w,h)
    desired=QRect(*(position or (areas[0].x()+50,areas[0].y()+50)),w,h)
    def overlap(area):
        part=area.intersected(desired)
        return part.width()*part.height() if not part.isEmpty() else 0
    area=max(areas,key=overlap)
    w,h=min(w,area.width()),min(h,area.height())
    if not overlap(area):
        return QRect(area.x()+(area.width()-w)//2,area.y()+(area.height()-h)//2,w,h)
    x=max(area.x(),min(desired.x(),area.right()-w+1))
    y=max(area.y(),min(desired.y(),area.bottom()-h+1))
    return QRect(x,y,w,h)
