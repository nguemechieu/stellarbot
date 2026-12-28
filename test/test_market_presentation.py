from types import SimpleNamespace

import pandas as pd
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from src.modules.frames.chart_canvas import MarketCanvas


def asset(code, issuer=None):
    return SimpleNamespace(code=code, issuer=issuer)


def test_pairs_labels_preserve_exact_identity_and_are_order_independent():
    xlm = asset("XLM")
    a = (xlm, asset("USDC", "issuer-A"))
    b = (xlm, asset("USDC", "issuer-B"))
    c = (asset("USDC", "issuer-B"), asset("EURC", "issuer-C"))
    labels = pair_labels([b, c, a, a])
    assert labels == pair_labels([a, c, b])
    assert labels[pair_key(a)] == "XLM/USDC · 1"
    assert labels[pair_key(b)] == "XLM/USDC · 2"
    assert labels[pair_key(c)] == "USDC/EURC"
    assert pair_labels([a])[pair_key(a)] == "XLM/USDC"
    assert "issuer-A" in pair_tooltip(a)
    assert "issuer-B" not in pair_tooltip(a)
    assert pair_key(a) != pair_key(b)


def test_interactive_chart_uses_observations_and_preserves_zoom(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    index = pd.date_range("2025-01-01", periods=60, freq="h", tz="UTC")
    frame = pd.DataFrame({
        "open": [1+i/100 for i in range(60)],
        "high": [1.02+i/100 for i in range(60)],
        "low": [.98+i/100 for i in range(60)],
        "close": [1.01+i/100 for i in range(60)],
        "volume": list(range(60)),
    }, index=index)
    chart = MarketCanvas(frame)
    chart.resize(960, 540)
    chart.show()
    app.processEvents()
    assert len(chart.rows) == len(chart.volumes) == len(chart.dates) == 60
    chart.zoom(.5)
    assert chart.visible_count == 30
    chart.offset = 5
    chart.set_frame(frame)
    assert (chart.visible_count, chart.offset) == (30, 5)
    chart.cursor = QPointF(200, 120)
    assert not chart.grab().isNull()
    chart.reset_view()
    assert (chart.visible_count, chart.offset) == (60, 0)
    chart.set_frame(pd.DataFrame())
    assert not chart.rows and not chart.volumes
    assert not chart.grab().isNull()
    chart.close()
    renko = MarketCanvas(frame, "renko")
    assert not renko.dates and not renko.volumes
    renko.close()
