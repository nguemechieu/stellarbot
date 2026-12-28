"""Portfolio evidence dialog inside the original Risk Management workspace."""
from datetime import datetime, timezone
from decimal import Decimal

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QHBoxLayout, QLineEdit,
    QTableWidget, QTableWidgetItem,
)
from stellarbot_app.portfolio_risk import PortfolioError, build_exposure, fresh
from src.modules.frames.workspace_ui import (
    LatestQuery, header, label, secondary, status_message, style_layout,
)


def _number(value):
    if value is None:
        return "Unavailable"
    return f"{value:,.7f}" if value == 0 or abs(value) >= Decimal("0.0000001") else format(value, ".4E")


def _percent(value):
    return "Unavailable" if value is None else f"{value*100:.2f}%"


def _timestamp(value):
    return "Unavailable" if value is None else value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class PortfolioExposureDialog(QDialog):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.bot = getattr(controller, "bot", None)
        self.snapshot = self.report = None
        self.requested_quote = None
        self.setWindowTitle("Portfolio exposure and risk")
        self.resize(1120, 680)
        layout = style_layout(self)
        header(layout, "Portfolio exposure", "Read-only gross balances and estimated liquidity-pool underlying exposure. "
               "Exact asset identities; indicative marks, never a spendable balance or executable quote.")
        self.scope = label(f"{getattr(controller, 'network', '')} · {getattr(controller, 'account_id', '')}")
        layout.addWidget(self.scope)
        row = QHBoxLayout()
        row.addWidget(label("Quote asset"))
        self.quote = QLineEdit("XLM")
        self.quote.setAccessibleName("Exact portfolio quote asset")
        self.quote.setMaxLength(69)
        self.quote.setPlaceholderText("XLM or CODE:PUBLIC_ISSUER")
        row.addWidget(self.quote, 1)
        self.refresh_button = secondary("Calculate exposure", self.refresh)
        self.account_button = secondary("Refresh account data", self.refresh_account)
        row.addWidget(self.refresh_button)
        row.addWidget(self.account_button)
        layout.addLayout(row)
        self.status = label("Calculate with available current account evidence.", "workspaceStatus")
        layout.addWidget(self.status)
        self.summary = label("No current valuation.")
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels([
            "Exact asset", "Direct quantity", "LP underlying est.", "Buying liabilities",
            "Selling liabilities", "Trustline authorized", "Price state", "Mid / quote",
            "Indicative value", "Gross weight",
        ])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setDefaultSectionSize(145)
        self.table.setColumnWidth(0, 260)
        self.table.verticalHeader().hide()
        layout.addWidget(self.table, 1)
        self.details = label("Top-of-book spreads are not executable liquidity. Stress: uniform 10% fall in "
                             "non-quote assets; no historical performance, debt or fiat valuation inferred.")
        layout.addWidget(self.details)
        layout.addWidget(secondary("Close", self.close))
        self.query = LatestQuery(self)
        self.query.ready.connect(self._completed)
        self.quote.textChanged.connect(self._quote_changed)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._validate_display)
        self.timer.start()

    def _scope_valid(self):
        return (self.bot is not None and self.controller.bot is self.bot
                and not getattr(self.controller, "offline", False))

    def _clear(self, message):
        self.report = None
        self.table.setRowCount(0)
        self.summary.setText("No current valuation.")
        self.details.setText("Current risk evidence is unavailable.")
        status_message(self.status, message, "unavailable")

    def _quote_changed(self):
        self._clear("Quote changed. Recalculate exposure.")

    def refresh_account(self):
        if not self._scope_valid():
            self._clear("Connect a Stellar account to refresh public data.")
            return
        self._clear("Refreshing account data. Calculate after the account and pool records are ready.")
        self.bot.refresh_public_records()

    def refresh(self):
        if not self._scope_valid():
            self._clear("Connect a Stellar account to calculate exposure.")
            return
        snapshot = self.bot.snapshot
        balances = self.bot.records.get("balances")
        pools = self.bot.records.get("liquidity")
        if (snapshot is None or balances.state != "ready"
                or snapshot.account_id != self.controller.account_id
                or snapshot.network != self.controller.network
                or not fresh(balances.observed_at, datetime.now(timezone.utc))
                or balances.observed_at < snapshot.observed_at):
            self._clear("Account evidence unavailable. Refresh account data.")
            return
        self.snapshot = snapshot
        self.report = None
        self.table.setRowCount(0)
        self.summary.setText("No current valuation.")
        self.details.setText("Current risk evidence is unavailable.")
        self.refresh_button.setEnabled(False)
        self.account_button.setEnabled(False)
        self.quote.setEnabled(False)
        status_message(self.status, "Checking current exact-asset market evidence…", "loading")
        quote = self.quote.text().strip()
        self.requested_quote = quote
        def calculate():
            try:
                return build_exposure(snapshot, quote=quote,
                                      pool_records=pools.rows if pools.state == "ready" else (),
                                      pool_observed_at=pools.observed_at if pools.state == "ready" else None)
            except PortfolioError as exc:
                return exc
        self.query.submit(calculate)

    def _completed(self, result, error):
        self.refresh_button.setEnabled(True)
        self.account_button.setEnabled(True)
        self.quote.setEnabled(True)
        if (not self._scope_valid() or self.bot.snapshot is not self.snapshot
                or self.quote.text().strip() != self.requested_quote):
            self._clear("Account observation changed. Calculate again.")
            return
        if isinstance(result, PortfolioError):
            self._clear(str(result))
            return
        if error or result is None:
            self._clear("Market provider unavailable. Try again.")
            return
        self.report = result
        if not self._validate_display():
            return
        self.summary.setText(
            f"Quote: {result.quote} · Priced assets: {result.priced_count}/{len(result.rows)} "
            f"· Unresolved pools: {len(result.unresolved_pools)}\n"
            f"Priced subtotal: {_number(result.priced_subtotal)} · Complete total: {_number(result.total_value)}\n"
            f"Largest weight: {_percent(result.largest_weight)} · HHI (0–1): {_number(result.concentration_hhi)} "
            f"· 10% non-quote stress loss: {_number(result.stress_loss)}")
        self.table.setRowCount(len(result.rows))
        for index, row in enumerate(result.rows):
            authorization = ("Yes" if row.authorized is True else "No" if row.authorized is False
                             else "Not known / applicable")
            rendered = (row.asset, _number(row.balance), _number(row.pool_underlying),
                        _number(row.buying_liabilities), _number(row.selling_liabilities), authorization,
                        row.price_state, _number(row.rate), _number(row.value), _percent(row.weight))
            for column, value in enumerate(rendered):
                item = QTableWidgetItem(value)
                item.setToolTip(value if column != 6 else
                                f"{row.price_state} · {_timestamp(row.price_observed_at)} · Spread bps: {_number(row.spread_bps)}")
                self.table.setItem(index, column, item)
        self.details.setText(
            f"Account last-modified ledger {result.account_ledger} · {_timestamp(result.account_observed_at)}\n"
            f"Horizon market ledger {result.market_ledger or 'Unavailable'} · {_timestamp(result.market_ledger_closed_at)}\n"
            f"Pool observation: {_timestamp(result.pool_observed_at)} · Marks: {_timestamp(result.observed_at)}\n"
            "Uniform adverse shock, not VaR or prediction. Midpoints aren't executable proceeds. "
            "Liabilities shown separately; no spendability, net equity or P&L claim.\n" +
            "\n".join(f"Unresolved pool {pool}: {reason}" for pool, reason in result.unresolved_pools))
        status_message(self.status, "Current indicative gross exposure." if result.complete else
                       "Partial valuation. Unknown positions are excluded, not zero; weights and stress unavailable.",
                       "ready" if result.complete else "unavailable")

    def _validate_display(self):
        if self.report is None:
            return False
        now = datetime.now(timezone.utc)
        if (not self._scope_valid() or self.bot.snapshot is not self.snapshot
                or self.bot.records.get("balances").state != "ready"
                or not fresh(self.report.account_observed_at, now)
                or (self.report.market_ledger_closed_at is not None
                    and not fresh(self.report.market_ledger_closed_at, now))
                or (any(row.pool_underlying > 0 for row in self.report.rows)
                    and (not fresh(self.report.pool_observed_at, now)
                         or self.bot.records.get("liquidity").state != "ready"))):
            self._clear("Evidence expired or account changed. Calculate again.")
            return False
        return True

