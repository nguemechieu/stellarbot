"""Offscreen tests for branded public-only workspace and observation reset."""
from datetime import datetime, timezone
from decimal import Decimal

from PySide6.QtWidgets import QApplication, QScrollArea
from stellar_sdk import Keypair

from stellarbot_app.public_account import AccountSnapshot, Balance
from stellarbot_app.watch_account import WatchAccountWindow


def test_brand_and_compact_window(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = WatchAccountWindow()
    window.resize(440, 420)
    window.show()
    app.processEvents()
    assert not window.windowIcon().isNull()
    assert not window.windowIcon().pixmap(32, 32).isNull()
    assert isinstance(window.centralWidget(), QScrollArea)
    assert window.centralWidget().verticalScrollBar().maximum() > 0
    assert window.network.currentText() == "testnet"
    assert window.account.accessibleName()
    assert window.table.accessibleName()
    assert window.native_metric.text() == "—"
    assert window.table.rowCount() == 0
    window.close()


def test_snapshot_metrics_identity_and_invalidation(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = WatchAccountWindow()
    account = Keypair.from_raw_ed25519_public_key(bytes([11]) * 32).public_key
    issuer = Keypair.from_raw_ed25519_public_key(bytes([12]) * 32).public_key
    snapshot = AccountSnapshot(account, "testnet", 25, datetime.now(timezone.utc), (
        Balance("XLM", "", Decimal("2.1234567"), None, "native"),
        Balance("XLM", issuer, Decimal("99"), False, "credit_alphanum4"),
    ))
    window.account.setText(account)
    generation = window._generation
    window._completed(generation, snapshot, "")
    assert window.native_metric.text() == "2.1234567"
    assert window.rows_metric.text().startswith("2 observed")
    assert window.table.item(1, 1).toolTip() == issuer
    assert window.table.item(1, 3).text() == "Not authorized"
    window.network.setCurrentText("mainnet")
    assert window.table.rowCount() == 0
    assert window.native_metric.text() == "—"
    window._completed(generation, snapshot, "")
    assert window.table.rowCount() == 0
    window._completed(window._generation, None, "Horizon unavailable.")
    assert window.status.property("state") == "error"
    assert window.native_metric.text() == "—"
    window.close()
