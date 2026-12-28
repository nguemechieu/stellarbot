"""DEX-specific theme colors, separate from transaction or market evidence."""
import re

_LIGHT = {
    "#111820":"#FFFFFF", "#35414F":"#B4C5D6", "#141C26":"#E8EFF5",
    "#FFB44B":"#805000", "#F1F5F9":"#183149", "#B7C8DA":"#3E556B",
    "#1B2838":"#E1EAF2", "#DCE8F5":"#203A52", "#3C4B5A":"#B7C9D9",
    "#15446A":"#C5DFF3", "#FFFFFF":"#142D46", "#7097BB":"#769AB5",
    "#17202A":"#FFFFFF", "#116F59":"#116F59", "#F3FFFA":"#FFFFFF",
    "#9D4052":"#9D4052", "#FFF4F6":"#FFFFFF", "#23374C":"#DCE6EF",
    "#8DA4B9":"#526B82", "#A7BCD0":"#526B82", "#173C38":"#D9F2E9",
    "#C9F8E7":"#216354", "#377E70":"#68A79B", "#147961":"#147961",
    "#80EBD8":"#0C6556", "#472D3A":"#F8E4E9", "#FBE0E4":"#8B3046",
    "#956171":"#C48D9D", "#A74458":"#A74458", "#F6A9B6":"#9F3850",
    "#101D2D":"#F7FAFD", "#142337":"#E7EFF6", "#69E8D1":"#166D5D",
    "#F3A0A0":"#9B344A", "#235A56":"#83B8A9", "#673747":"#CF96A8",
}


def light_appearance(controller):
    prefs=getattr(controller,"window_preferences",None)
    return prefs is not None and prefs.get("appearance","dark")=="light"


def dex_style(controller,source):
    if not light_appearance(controller):
        return source
    # Pair explicit dark foreground/background rules using a single substitution,
    # preserving color roles and never modifying numeric or execution values.
    result=re.sub(r"#[0-9a-fA-F]{6}",lambda m:_LIGHT.get(m[0].upper(),m[0]),source)
    # Dark selected Buy/Sell foreground must stay white on saturated colors.
    result=result.replace("background:#147961; color:#142D46","background:#147961; color:#FFFFFF")
    result=result.replace("background:#A74458; color:#142D46","background:#A74458; color:#FFFFFF")
    return result


def dex_color(controller,color):
    return _LIGHT.get(color,color) if light_appearance(controller) else color
