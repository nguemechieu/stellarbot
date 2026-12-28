"""Exercise the actual GUI entrypoint without external services."""
from decimal import Decimal
from pathlib import Path
import json
import time
from threading import Event

import pytest
from PySide6.QtCore import QDateTime, QTimeZone
from PySide6.QtWidgets import QApplication, QFileDialog

from stellarbot_app.research import ResearchCancelled, ResearchError, read_dataset, run_research
from stellarbot_app.research_workspace import ResearchWorkspace, _sample
from stellarbot_app.watch_account import WatchAccountWindow
from test_research import fixture, raw, AS_OF


def wait_for(app, predicate):
    end = time.monotonic() + 5
    while not predicate() and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    assert predicate()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def load_input(window, path):
    window.dataset_path.setText(str(path))
    window.cutoff.setDateTime(QDateTime.fromSecsSinceEpoch(AS_OF, QTimeZone.utc()))


def test_cancellation_at_engine_boundaries(tmp_path):
    path = tmp_path / "sample.json"
    data = raw(fixture())
    path.write_bytes(data)
    with pytest.raises(ResearchCancelled):
        read_dataset(path, cancelled=lambda: True)
    with pytest.raises(ResearchCancelled):
        run_research(data, AS_OF, cancelled=lambda: True)
    calls = []
    def after_validation():
        calls.append(1)
        return len(calls) >= 3
    with pytest.raises(ResearchCancelled):
        run_research(data, AS_OF, cancelled=after_validation)
    with pytest.raises(ResearchError, match="regular"):
        read_dataset(tmp_path)


def test_actual_desktop_research_end_to_end(app, tmp_path, monkeypatch):
    # Use a deterministic local synthetic dataset, not live market data.
    data = raw(fixture())
    path = tmp_path / "candles.json"
    path.write_bytes(data)
    account = WatchAccountWindow()
    account.show()
    account.research_button.click()
    window = account._research_workspace
    assert window.isVisible()
    assert window.windowTitle().endswith("Paper research")
    window.run_button.click()
    assert "Choose a local" in window.status.text()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), "JSON"))
    window.browse.click()
    window.cutoff.setDateTime(QDateTime.fromSecsSinceEpoch(AS_OF, QTimeZone.utc()))
    window.fields["initial_cash"].setText("0")
    window.run_button.click()
    assert "Invalid initial cash" in window.status.text()
    assert not window.export_button.isEnabled()
    window.fields["initial_cash"].setText("100")
    window.run_button.click()
    wait_for(app, lambda: not window._busy)
    assert window.report == run_research(data, AS_OF)
    assert window.metrics["equity"].text() == window.report["ending_equity_quote"]
    assert window.metrics["fills"].text() == "0"
    assert "no trades" in window.status.text()
    assert "unverified" in window.evidence.toPlainText()
    assert window.equity_plot.points and window.drawdown_plot.points
    assert window.fills.rowCount() == 0
    assert not window.grab().isNull()
    assert not window.equity_plot.grab().isNull()
    assert not window.drawdown_plot.grab().isNull()  # actual offscreen plot rendering
    output = tmp_path / "report.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(output), "JSON"))
    window.export_button.click()
    assert json.loads(output.read_text()) == window.report
    output.write_text("preserve")
    window.export_button.click()
    assert output.read_text() == "preserve"
    assert "already exists" in window.status.text()
    window.fields["fee_bps"].setText("20")
    assert window.report is None and not window.export_button.isEnabled()
    assert not window.equity_plot.points and window.metrics["equity"].text() == "—"
    window.close()
    account.close()


def test_research_error_and_cancel_do_not_retain_report(app, tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}")
    window = ResearchWorkspace()
    load_input(window, invalid)
    window.run_button.click()
    wait_for(app, lambda: not window._busy)
    assert window.report is None and window.status.property("state") == "error"
    assert not window.export_button.isEnabled()
    window.close()

    started, observed_cancel = Event(), Event()
    def slow(data, cutoff, config, *, cancelled):
        started.set()
        end = time.monotonic() + 4
        while not cancelled() and time.monotonic() < end:
            time.sleep(.01)
        if cancelled():
            observed_cancel.set()
            raise ResearchCancelled("Cancelled.")
        return run_research(data, cutoff, config)
    source = tmp_path / "valid.json"
    source.write_bytes(raw(fixture()))
    window = ResearchWorkspace(evaluator=slow)
    load_input(window, source)
    window.run_button.click()
    wait_for(app, started.is_set)
    assert not window.run_button.isEnabled()
    window.cancel_button.click()
    wait_for(app, lambda: not window._busy)
    assert observed_cancel.is_set()
    assert window.report is None and not window.export_button.isEnabled()
    assert "cancelled" in window.status.text().lower()
    old_generation = window._generation - 1
    window._completed(old_generation, run_research(source.read_bytes(), AS_OF), "")
    assert window.report is None
    window.close()


def test_simulated_trade_evidence_and_chart_extrema(app):
    prices = [str(100 - i) for i in range(35)] + [str(Decimal("66.1") + Decimal(i) / 10) for i in range(15)]
    data = raw(fixture(prices))
    result = run_research(data, AS_OF)
    window = ResearchWorkspace()
    window._active_generation = window._generation
    window._completed(window._generation, result, "")
    assert len(result["fills"]) > 0
    assert window.fills.rowCount() == len(result["fills"])
    assert "No orders" in window.status.text()
    assert window.fills.item(0, 0).text() == "BUY"
    window.show()
    app.processEvents()
    assert not window.grab().isNull()
    assert not window.equity_plot.grab().isNull()
    assert not window.drawdown_plot.grab().isNull()
    window.close()
    points = [(i, Decimal(i % 20)) for i in range(5000)]
    preview = _sample(points)
    assert preview[0] == points[0] and preview[-1] == points[-1]
    assert max(v for _, v in preview) == 19
    assert min(v for _, v in preview) == 0
    assert len(preview) <= 1002


def test_bad_report_and_late_job_do_not_change_active_state(app):
    window = ResearchWorkspace()
    window._generation = 5
    window._active_generation = 5
    window._set_busy(True)
    window._completed(4, None, "old result")
    assert window._busy and window.run_button.isEnabled() is False
    window._completed(5, {"mode": "offline_paper_research"}, "")
    assert window.report is None
    assert "Unexpected" in window.status.text()
    window._active_generation = 5
    window._completed(5, {"mode": "offline_paper_research",
                           "source_verification": "user_supplied_unverified",
                           "status": "no_trades", "equity_curve": []}, "")
    assert window.report is None and "Invalid research evidence" in window.status.text()
    window.close()
