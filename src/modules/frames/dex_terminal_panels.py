"""TradeAdviser-inspired desktop panels; all execution uses existing wallet review."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from os import environ

from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QComboBox,
    QPushButton, QTabWidget, QWidget, QLayout, QSizePolicy,
)

from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from stellarbot_app.market_watchlist import pair_text, load_watchlist
from stellarbot_app.market_intelligence import recent_trades
from stellarbot_app.wallet_operations import amount, _price
from src.modules.frames.market_intelligence_dialog import table, fill, utc
from src.modules.frames.workspace_ui import (
    LatestQuery, asset_identity, label, secondary, status_message,
)


def panel(widget, title):
    widget.setObjectName("dexPanel")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(10, 9, 10, 9)
    layout.setSpacing(6)
    layout.addWidget(label(title, "sectionTitle"))
    return layout


class MarketRail(QFrame):
    """Search exact market catalog, and open through the original chart manager."""
    def __init__(self, parent, controller, open_market):
        super().__init__(parent)
        self.setMinimumWidth(155)
        self.setMaximumWidth(245)
        self.catalog = ()
        self.settings = QSettings("StellarBot","MarketWatchlist")
        self.storage = f"markets/{controller.network}/{controller.account_id}"
        self.active = None
        self.open_market = open_market
        layout = panel(self, "Markets")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search asset / issuer")
        self.search.setAccessibleName("Search Stellar markets")
        self.search.textChanged.connect(self.render)
        layout.addWidget(self.search)
        self.mode=QComboBox()
        self.mode.addItems(["All markets","My watchlist"])
        self.mode.currentIndexChanged.connect(self.render)
        layout.addWidget(self.mode)
        self.markets = QListWidget()
        self.markets.setAccessibleName("Issuer-qualified markets")
        self.markets.itemActivated.connect(self.choose)
        self.markets.itemClicked.connect(self.choose)
        layout.addWidget(self.markets, 1)
        self.count = label("No catalog")
        layout.addWidget(self.count)

    def set_catalog(self, pairs):
        self.catalog = tuple(pairs)
        self.render()

    def set_market(self, pair):
        self.active = pair_key(pair) if pair else None
        self.render()

    def render(self, *_):
        term = self.search.text().strip().casefold()
        self.settings.sync()
        saved=load_watchlist(self.settings.value(self.storage,None),self.catalog)
        catalog=tuple({pair_key(pair):pair for pair in (*self.catalog,*saved)}.values())
        names = pair_labels(catalog)
        self.markets.clear()
        for pair in (saved if self.mode.currentIndex()==1 else catalog):
            name = names[pair_key(pair)]
            detail = pair_tooltip(pair)
            if term and term not in (name + " " + detail).casefold():
                continue
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, pair)
            item.setToolTip(detail)
            self.markets.addItem(item)
            if pair_key(pair) == self.active:
                self.markets.setCurrentItem(item)
        self.count.setText(f"{self.markets.count()} exact markets · catalog")

    def choose(self, item):
        pair = item.data(Qt.UserRole)
        if pair:
            self.open_market(pair)


class OrderTicket(QFrame):
    """Single pair-bound limit ticket, even when a derived chart is selected."""
    def __init__(self, parent, controller, bot):
        super().__init__(parent)
        self.controller, self.bot = controller, bot
        self.scope = (controller.network, controller.account_id)
        self.pair = None
        self.side = "buy"
        self.setMinimumWidth(228)
        self.setMaximumWidth(350)
        layout = panel(self, "Order ticket")
        # Propagate explicit form minimums through the nested splitters.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.market = label("Select market", "workspaceChip")
        layout.addWidget(self.market)
        self.identity = label("")
        layout.addWidget(self.identity)
        sides = QHBoxLayout()
        self.buy = QPushButton("Buy",objectName="dexBuySide")
        self.sell = QPushButton("Sell",objectName="dexSellSide")
        for button, side in ((self.buy, "buy"), (self.sell, "sell")):
            button.setCheckable(True)
            button.clicked.connect(lambda _, s=side: self.set_side(s))
            sides.addWidget(button)
        layout.addLayout(sides)
        layout.addWidget(label("Limit order · funded spot only"))
        self.quantity_label = label("Base quantity")
        layout.addWidget(self.quantity_label)
        self.quantity = QLineEdit()
        self.quantity.setPlaceholderText("0.0000000")
        self.quantity.setAccessibleName("Base order quantity")
        layout.addWidget(self.quantity)
        self.price_label = label("Limit price (quote / base)")
        layout.addWidget(self.price_label)
        self.price = QLineEdit()
        self.price.setPlaceholderText("0.0000000")
        self.price.setAccessibleName("Limit price")
        layout.addWidget(self.price)
        self.estimate = label("Order value —", "workspaceChip")
        layout.addWidget(self.estimate)
        self.balance = label("Observed wallet balance —")
        layout.addWidget(self.balance)
        self.mode = label("")
        layout.addWidget(self.mode)
        self.review = QPushButton("Review limit buy…")
        self.review.setAccessibleName("Review wallet-authorized limit order")
        self.review.clicked.connect(self.open_review)
        layout.addWidget(self.review)
        self.status = label("No order submitted.", "workspaceStatus")
        layout.addWidget(self.status)
        layout.addStretch()
        self.quantity.textChanged.connect(self.refresh_ticket)
        self.price.textChanged.connect(self.refresh_ticket)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.refresh_ticket() if self.isVisible() else None)
        self.timer.start(1000)
        self.set_side("buy")

    def protect_controls(self):
        """Never let platform style or font metrics shrink a financial control."""
        for widget in (self.buy, self.sell, self.quantity, self.price, self.review):
            widget.ensurePolished()
            height = max(38, widget.minimumSizeHint().height())
            if widget.minimumHeight() != height:
                widget.setMinimumHeight(height)
            policy=widget.sizePolicy()
            if (policy.horizontalPolicy(),policy.verticalPolicy())!=(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed):
                widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def showEvent(self,event):
        super().showEvent(event)
        self.protect_controls()
        self.refresh_ticket()

    def current(self):
        return (self.controller.bot is self.bot
                and (self.controller.network, self.controller.account_id) == self.scope
                and not getattr(self.controller, "offline", False))

    def set_market(self, pair):
        if pair != self.pair:
            self.pair = pair
            self.quantity.clear()
            self.price.clear()
            status_message(self.status, "New market · review a new order.", "idle")
        if pair:
            base, quote = pair
            self.market.setText(f"{base.code} / {quote.code}")
            self.market.setToolTip(pair_tooltip(pair))
            # Full issuer is available on click/focus via tooltip, not inferred from code.
            self.identity.setText("\n".join(f"{a.code} · {a.issuer[:6]}…{a.issuer[-6:]}" if a.issuer else "XLM · native" for a in pair))
            self.identity.setToolTip(pair_tooltip(pair))
            self.quantity_label.setText(f"Quantity ({base.code})")
            self.price_label.setText(f"Limit price ({quote.code} / {base.code})")
        else:
            self.market.setText("Select market")
            self.identity.setText("")
            self.identity.setToolTip("")
            self.market.setToolTip("")
        self.refresh_ticket()

    def set_side(self, side):
        self.side = side
        self.buy.setChecked(side == "buy")
        self.sell.setChecked(side == "sell")
        self.review.setText(f"Review limit {side}…")
        self.review.setProperty("side", side)
        self.review.style().unpolish(self.review)
        self.review.style().polish(self.review)
        self.protect_controls()
        self.refresh_ticket()

    def terms(self):
        if not self.pair:
            raise ValueError
        qty = amount(self.quantity.text().strip())
        price = self.price.text().strip()
        _price(price)
        return format(qty, "f"), price

    def refresh_ticket(self, *_):
        valid = False
        self.estimate.setText("Order value —")
        if self.pair:
            try:
                qty, price = self.terms()
                self.estimate.setText(f"Limit value {Decimal(qty)*Decimal(price):.10g} {self.pair[1].code}")
                valid = True
            except (ValueError, InvalidOperation, ArithmeticError):
                pass
        self.review.setEnabled(valid and self.current())
        self.balance.setText("Observed wallet balance —")
        records = getattr(self.bot, "records", None)
        if self.pair and self.current() and records is not None:
            observation = records.get("balances")
            if observation.state == "ready" and observation.observed_at is not None and 0 <= (datetime.now(timezone.utc)-observation.observed_at).total_seconds() <= 120:
                spending = self.pair[1 if self.side == "buy" else 0]
                exact = pair_text(self.pair)[1 if self.side == "buy" else 0]
                rows = [row for row in observation.rows if asset_identity(row) == exact]
                if len(rows) == 1:
                    self.balance.setText(f"Observed balance: {rows[0].get('balance','—')} {spending.code}\nNot spendable balance · reserves and liabilities checked at review.")
        mainnet = self.scope[0] == "mainnet"
        allowed = environ.get("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS") == "1"
        self.mode.setText("Offline / retired session" if not self.current() else
                          "Mainnet · review only; submission disabled" if mainnet and not allowed else
                          "Mainnet · external wallet signature required" if mainnet else
                          "Testnet · external wallet signature required")

    def use_price(self, pair, price):
        if pair == self.pair and self.current():
            self.price.setText(str(price))

    def open_review(self):
        if not self.current():
            return
        try:
            qty, price = self.terms()
        except (ValueError, InvalidOperation, ArithmeticError):
            return
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        base, quote = pair_text(self.pair)
        dialog = WalletOperationDialog(self, self.controller, self.side, first=base,
                                       second=quote, quantity=qty, limit_price=price)
        dialog.exec()
        dialog.deleteLater()
        status_message(self.status, "Review closed · check offers or transaction status.", "idle")


class RecentTrades(QFrame):
    """Bounded exact-pair market tape; no claims about aggressor or settlement."""
    def __init__(self, parent, controller, *, reader=recent_trades):
        super().__init__(parent)
        self.controller, self.bot = controller, controller.bot
        self.scope = (controller.network, controller.account_id)
        self.pair = None
        self.reader = reader
        self.query = LatestQuery(self)
        self.query.ready.connect(self.complete)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        row = QHBoxLayout()
        self.status = label("Select a market")
        self.refresh = secondary("Refresh recent trades", self.read)
        row.addWidget(self.status, 1)
        row.addWidget(self.refresh)
        layout.addLayout(row)
        self.table = table(["Ledger close (UTC)", "Price (quote/base)", "Base amount", "Quote amount", "Provider side"])
        layout.addWidget(self.table, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.read() if self.isVisible() else None)
        self.timer.start(30000)

    def current(self):
        return (self.controller.bot is self.bot and
                (self.controller.network,self.controller.account_id) == self.scope
                and not getattr(self.controller,"offline",False))

    def set_market(self, pair):
        if pair != self.pair:
            self.pair = pair
            self.query.invalidate()
            fill(self.table, [])
            self.status.setText("Refresh to read this exact market.")
            if self.isVisible():
                self.read(replace=True)

    def showEvent(self,event):
        super().showEvent(event)
        self.read()

    def read(self, *, replace=False):
        self.refresh.setEnabled(bool(self.pair) and self.current())
        if not self.pair or not self.current():
            self.query.invalidate()
            fill(self.table, [])
            self.status.setText("Offline or no active market.")
            return
        if self.query.busy and not replace:
            return
        base, quote = pair_text(self.pair)
        fill(self.table, [])
        self.status.setText("Reading public recent trades…")
        self.query.submit(lambda: self.reader(self.scope[0], base, quote, limit=30))

    def complete(self, report, error):
        if not self.current() or not self.pair:
            fill(self.table, [])
            self.status.setText("No current market observation.")
            return
        expected = pair_key(self.pair)
        if error or report is None or report.network != self.scope[0] or (*report.base, *report.quote) != expected:
            fill(self.table, [])
            self.status.setText("Recent trades unavailable · refresh to retry.")
            return
        age = int(datetime.now(timezone.utc).timestamp()) - report.observed_at
        if not 0 <= age <= 120:
            fill(self.table, [])
            self.status.setText("Recent trade observation stale.")
            return
        fill(self.table, [(utc(p.closed_at),p.observed_price,p.base_amount,p.quote_amount,p.provider_side) for p in report.trades])
        self.status.setText(f"Horizon ledger {report.ledger} · {len(report.trades)} recent prints · provider side, not aggressor.")
