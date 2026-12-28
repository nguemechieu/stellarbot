"""TradeAdviser-inspired desktop panels; all execution uses existing wallet validation."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json

from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QComboBox,
    QPushButton, QTabWidget, QWidget, QLayout, QSizePolicy,
)

from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from stellarbot_app.market_watchlist import pair_text, load_watchlist, MAX_WATCH
from stellarbot_app.market_intelligence import recent_trades
from stellarbot_app.wallet_operations import amount, WalletOperationError
from stellarbot_app.dex_orders import order_price
from stellarbot_app.dex_market import read_order_quote, market_intent, OrderQuote, DEFAULT_SLIPPAGE_BPS
from stellarbot_app.workspace_preferences import WorkspacePreferences
from src.modules.frames.market_intelligence_dialog import table, fill, utc
from src.modules.frames.dex_appearance import dex_style
from src.modules.frames.manual_trade_runner import ManualTradeRunner
from src.modules.frames.workspace_ui import (
    LatestQuery, asset_identity, label, secondary, status_message,
)


def panel(widget, title):
    widget.setObjectName("dexPanel")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(6, 5, 6, 5)
    layout.setSpacing(4)
    layout.addWidget(label(title.upper(), "dexPanelTitle"))
    return layout


class MarketRail(QFrame):
    """Search exact market catalog, and open through the original chart manager."""
    def __init__(self, parent, controller, open_market):
        super().__init__(parent)
        self.setMinimumWidth(155)
        self.setMaximumWidth(245)
        self.catalog = ()
        self.preferences=WorkspacePreferences.from_controller(controller)
        self.settings = QSettings("StellarBot","MarketWatchlist")
        self.storage = f"markets/{controller.network}/{controller.account_id}"
        self.active = None
        self.open_market = open_market
        layout = panel(self, "Watchlist / markets")
        self.market_summary = label("Select an exact market", "dexMarketSummary")
        layout.addWidget(self.market_summary)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find market")
        self.search.setAccessibleName("Search Stellar markets")
        self.search.textChanged.connect(self.render)
        layout.addWidget(self.search)
        self.mode=QComboBox()
        self.mode.addItems(["All markets","My watchlist"])
        self.mode.setCurrentIndex(self.preferences.get("watchlist_mode",0))
        self.mode.currentIndexChanged.connect(self.render)
        self.mode.currentIndexChanged.connect(lambda index:self.preferences.set("watchlist_mode",index))
        layout.addWidget(self.mode)
        self.markets = QListWidget()
        self.markets.setAccessibleName("Issuer-qualified markets")
        self.markets.itemActivated.connect(self.choose)
        self.markets.itemClicked.connect(self.choose)
        layout.addWidget(self.markets, 1)
        self.watch_button = secondary("+ Watch market", self.watch_selected)
        layout.addWidget(self.watch_button)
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

    def watch_selected(self):
        item = self.markets.currentItem()
        if item is None:
            return
        pair = item.data(Qt.UserRole)
        self.settings.sync()
        saved = load_watchlist(self.settings.value(self.storage, None), self.catalog)
        if pair_key(pair) not in {pair_key(p) for p in saved}:
            if len(saved) >= MAX_WATCH:
                self.count.setText(f"Watchlist full ({MAX_WATCH}); manage it in Watchlist & alerts.")
                return
            saved.append(pair)
            self.settings.setValue(self.storage, json.dumps([pair_text(p) for p in saved]))
            self.settings.sync()
        self.mode.setCurrentIndex(1)
        self.render()

    def choose(self, item):
        pair = item.data(Qt.UserRole)
        if pair:
            self.open_market(pair)


def current_balances(controller, bot, scope):
    """Display balances only from a fresh, current account observation."""
    if (controller.bot is not bot
            or (controller.network, controller.account_id) != scope
            or getattr(controller, "offline", False)):
        return None, "Offline or retired"
    records = getattr(bot, "records", None)
    if records is None:
        return None, "Unavailable"
    observation = records.get("balances")
    if (observation.state != "ready" or observation.observed_at is None
            or not 0 <= (datetime.now(timezone.utc)-observation.observed_at).total_seconds() <= 120):
        return None, "Refreshing" if observation.state == "loading" else "Stale / unavailable"
    return observation.rows, f"Observed {observation.observed_at:%H:%M:%S} UTC"


def balance_display(rows, exact):
    """An absent trustline is not a fabricated zero; duplicate rows fail closed."""
    if rows is None:
        return "Unavailable"
    matches = [row for row in rows if asset_identity(row) == exact]
    if not matches:
        return "No trustline" if exact != "XLM" else "Unavailable"
    if len(matches) != 1:
        return "Unavailable"
    row = matches[0]
    return str(row.get("balance", "Unavailable")) + (
        " · restricted" if exact != "XLM" and row.get("is_authorized") is not True else "")


class WalletBalanceStrip(QFrame):
    """Persistent XLM and issuer-qualified USDC visibility independent of trade side."""
    def __init__(self, parent, controller, bot, show_assets):
        super().__init__(parent)
        self.controller, self.bot = controller, bot
        self.scope = (controller.network, controller.account_id)
        self.preferences=WorkspacePreferences.from_controller(controller)
        self.setObjectName("dexWalletStrip")
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(6)
        row.addWidget(label("WALLET", "dexPanelTitle"))
        self.xlm = label("XLM —", "dexBalance")
        row.addWidget(self.xlm)
        self.usdc = QComboBox()
        self.usdc.setAccessibleName("USDC balance by issuer")
        self.usdc.setMinimumContentsLength(18)
        self.usdc.setMaximumWidth(330)
        self.usdc.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.usdc.currentIndexChanged.connect(self._save_usdc)
        row.addWidget(self.usdc, 1)
        self.status = label("Waiting for balance")
        row.addWidget(self.status, 1)
        row.addWidget(secondary("Assets", show_assets))
        self.refresh_button = secondary("Refresh", self.request_refresh)
        self.refresh_button.setAccessibleName("Refresh wallet balances")
        row.addWidget(self.refresh_button)
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.refresh() if self.isVisible() else None)
        self.timer.start(1000)

    def _save_usdc(self,*_):
        value=self.usdc.currentData()
        if value and self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==self.scope:
            self.preferences.set("wallet_usdc",value)

    def request_refresh(self):
        if (self.controller.bot is self.bot and
                (self.controller.network,self.controller.account_id)==self.scope
                and not getattr(self.controller,"offline",False)):
            self.bot.refresh_public_records()
        self.refresh()

    def refresh(self):
        rows, status = current_balances(self.controller, self.bot, self.scope)
        self.xlm.setText("XLM · " + balance_display(rows, "XLM"))
        old = self.usdc.currentData() or self.preferences.get("wallet_usdc")
        # No code-only aggregation: each issuer gets its own selectable balance.
        ids = sorted({asset_identity(row) for row in rows or ()
                      if row.get("asset_code") == "USDC" and row.get("asset_issuer")})
        entries = [(f"USDC · {balance_display(rows, exact)} · {exact[-6:]}", exact) for exact in ids]
        if not entries:
            entries = [("USDC · " + ("Unavailable" if rows is None else "No trustline"), None)]
        if [(self.usdc.itemText(i), self.usdc.itemData(i)) for i in range(self.usdc.count())] != entries:
            self.usdc.blockSignals(True)
            self.usdc.clear()
            for name, exact in entries:
                self.usdc.addItem(name, exact)
                self.usdc.setItemData(self.usdc.count()-1, exact or name, Qt.ItemDataRole.ToolTipRole)
            index = self.usdc.findData(old)
            if index >= 0:
                self.usdc.setCurrentIndex(index)
            self.usdc.blockSignals(False)
        self.usdc.setToolTip(self.usdc.currentData() or self.usdc.currentText())
        self.status.setText(status + " · not spendable")
        self.refresh_button.setEnabled(
            self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==self.scope
            and not getattr(self.controller,"offline",False))


ORDER_TICKET_STYLE = """
QFrame#dexPanel { background:#111820; border:1px solid #35414F; border-radius:8px; }
QLabel#dexPanelTitle { color:#FFB44B; font-size:12px; font-weight:700; }
QLabel#workspaceSubtitle { color:#B7C8DA; }
QLabel#workspaceChip { padding:3px 5px; border-radius:5px; }
QPushButton { padding:4px 7px; min-height:18px; }
QLineEdit, QComboBox { padding:3px 5px; min-height:18px; }
QLabel#workspaceStatus { padding:4px 6px; }
QPushButton#dexBuySide { background:#173C38; color:#C9F8E7; border:1px solid #377E70; }
QPushButton#dexBuySide:checked { background:#147961; color:#FFFFFF; border:2px solid #80EBD8; }
QPushButton#dexSellSide { background:#472D3A; color:#FBE0E4; border:1px solid #956171; }
QPushButton#dexSellSide:checked { background:#A74458; color:#FFFFFF; border:2px solid #F6A9B6; }
QPushButton[side="buy"] { background:#116F59; color:#F3FFFA; }
QPushButton[side="sell"] { background:#9D4052; color:#FFF4F6; }
QPushButton[side]:disabled { background:#23374C; color:#A7BCD0; }
"""


class OrderTicket(QFrame):
    """One exact-pair Market/Limit ticket shared by trading entry points."""
    def __init__(self, parent, controller, bot):
        super().__init__(parent)
        self.controller, self.bot = controller, bot
        self.scope = (controller.network, controller.account_id)
        self.preferences=WorkspacePreferences.from_controller(controller)
        self._restoring=True
        self.pair = None
        self.side = self.preferences.get("order_side","buy")
        self.order_quote=None
        self.quote_request=None
        self.quote_query=LatestQuery(self)
        self.quote_query.ready.connect(self.quote_complete)
        self.auto_limit=None
        self.runner=ManualTradeRunner(self,controller,bot)
        self.runner.finished.connect(self.order_finished)
        self._submitted_key=None
        self._checking=False
        self.setMinimumWidth(228)
        self.setMaximumWidth(350)
        layout = panel(self, "Order ticket")
        # Standalone OrderBook and candle tickets must share the integrated desk styling.
        self.setStyleSheet(dex_style(controller,ORDER_TICKET_STYLE))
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
        self.order_type=QComboBox()
        self.order_type.setAccessibleName("Order type")
        self.order_type.addItem("Limit","limit")
        self.order_type.addItem("Market","market")
        self.order_type.setCurrentIndex(self.order_type.findData(self.preferences.get("order_type","limit")))
        layout.addWidget(self.order_type)
        self.order_note=label("Funded limit order · may remain open and fill after logout.")
        layout.addWidget(self.order_note)
        self.quantity_label = label("Base quantity")
        layout.addWidget(self.quantity_label)
        self.quantity = QLineEdit()
        self.quantity.setPlaceholderText("0.0000000")
        self.quantity.setAccessibleName("Base order quantity")
        layout.addWidget(self.quantity)
        self.price_label = label("Limit price (quote / base)")
        layout.addWidget(self.price_label)
        self.price = QLineEdit()
        self.price.setPlaceholderText("Decimal price or exact n/d")
        self.price.setAccessibleName("Limit price")
        layout.addWidget(self.price)
        self.current_price=secondary("Use current ask",self.request_quote)
        layout.addWidget(self.current_price)
        self.quote_status=label("Current price not requested.")
        layout.addWidget(self.quote_status)
        self.slippage_label=label("Maximum slippage")
        self.slippage=QComboBox()
        self.slippage.setAccessibleName("Maximum market slippage")
        for bps in (10,25,DEFAULT_SLIPPAGE_BPS,100):
            self.slippage.addItem(f"{bps/100:.2f}%",bps)
        self.slippage.setCurrentIndex(self.slippage.findData(self.preferences.get("slippage_bps",DEFAULT_SLIPPAGE_BPS)))
        layout.addWidget(self.slippage_label)
        layout.addWidget(self.slippage)
        self.estimate = label("Order value —", "workspaceChip")
        layout.addWidget(self.estimate)
        self.balance = label("Observed wallet balance —")
        self.mode = label("")
        layout.addWidget(self.mode)
        self.review = QPushButton("Place limit buy")
        self.review.setAccessibleName("Place wallet-authorized limit order")
        self.review.setToolTip("Submit the exact pair, amount and price. Maximum network fee 0.01 XLM; balance and reserves checked first.")
        self.review.clicked.connect(self.open_review)
        layout.addWidget(self.review)
        self.blocker=label("", "workspaceStatus")
        self.blocker.setAccessibleName("Order placement readiness")
        layout.addWidget(self.blocker)
        self.enable_trading=secondary("Enable trading",self.enable_trading_here)
        layout.addWidget(self.enable_trading)
        self.pending_check=secondary("Check outstanding transaction",self.open_pending)
        layout.addWidget(self.pending_check)
        self.status = label("", "workspaceStatus")
        self.status.setAccessibleName("Order error")
        self.status.hide()
        layout.addWidget(self.status)
        layout.addWidget(self.balance)
        layout.addStretch()
        self.quantity.textChanged.connect(self.refresh_ticket)
        self.price.textChanged.connect(self.refresh_ticket)
        self.order_type.currentIndexChanged.connect(self.change_type)
        self.slippage.currentIndexChanged.connect(self.refresh_ticket)
        self.slippage.currentIndexChanged.connect(lambda *_:self._save_preference("slippage_bps",self.slippage.currentData()))
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.refresh_ticket() if self.isVisible() else None)
        self.timer.start(1000)
        self.set_side(self.side)
        self.change_type()
        self._restoring=False

    def _save_preference(self,key,value):
        if not self._restoring and self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==self.scope:
            self.preferences.set(key,value)

    def protect_controls(self):
        """Never let platform style or font metrics shrink a financial control."""
        for widget in (self.buy, self.sell, self.order_type,self.quantity, self.price,self.current_price,self.slippage,self.review):
            widget.ensurePolished()
            height = max(32 if widget is self.review else 28, widget.minimumSizeHint().height())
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
        changed=pair != self.pair
        if changed:
            self._clear_quote()
            self.pair = pair
            self.quantity.clear()
            self.price.clear()
            if not self.runner.busy:
                self.status.clear()
                self.status.hide()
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
        if changed and self.order_type.currentData()=="market" and pair and self.current():
            self.request_quote()

    def _clear_quote(self):
        self.quote_query.invalidate()
        self.order_quote=None
        self.quote_request=None
        if self.auto_limit is not None and self.price.text()==self.auto_limit:
            self.price.clear()
        self.auto_limit=None
        self.quote_status.setText("Current price not requested.")

    def change_type(self,*_):
        self._save_preference("order_type",self.order_type.currentData())
        market=self.order_type.currentData()=="market"
        self._clear_quote()
        self.price_label.setVisible(not market)
        self.price.setVisible(not market)
        self.slippage.setVisible(market)
        self.slippage_label.setVisible(market)
        self.order_note.setText("Atomic market order · price bounded, no resting offer." if market else
                                "Funded limit order · may remain open and fill after logout.")
        self._update_order_controls()
        if market and self.pair and self.current():
            self.request_quote()

    def set_side(self, side):
        self._save_preference("order_side",side)
        changed=side!=self.side
        if changed:
            self._clear_quote()
        self.side = side
        self.buy.setChecked(side == "buy")
        self.sell.setChecked(side == "sell")
        self._update_order_controls()
        if changed and self.order_type.currentData()=="market" and self.pair and self.current():
            self.request_quote()

    def _update_order_controls(self):
        mode=self.order_type.currentData()
        self.review.setText(f"Place {mode} {self.side}")
        self.current_price.setText("Refresh market price" if mode=="market" else
                                   "Use current ask" if self.side=="buy" else "Use current bid")
        self.review.setAccessibleName(f"Place wallet-authorized {mode} order")
        self.review.setProperty("side", self.side)
        self.review.style().unpolish(self.review)
        self.review.style().polish(self.review)
        self.protect_controls()
        self.refresh_ticket()

    def request_quote(self,*_):
        if self.runner.busy:
            return
        if not self.pair or not self.current():
            self.quote_status.setText("Select an online market first.")
            return
        if self.quote_request is not None:
            return
        self.order_quote=None
        scope=self.scope
        base,quote=pair_text(self.pair)
        side=self.side
        mode=self.order_type.currentData()
        self.quote_request=(scope,(base,quote),side,mode,self.price.text())
        self.quote_status.setText("Reading current bid/ask and ledger…")
        self.current_price.setEnabled(False)
        self.refresh_ticket()
        def read():
            try:
                return read_order_quote(*scope,side,base,quote),""
            except WalletOperationError as exc:
                return None,str(exc)
        self.quote_query.submit(read)

    def quote_complete(self,result,error):
        request=self.quote_request
        self.quote_request=None
        self.order_quote=None
        if request is None or not self.current() or not self.pair:
            self.refresh_ticket()
            return
        if request[:4]!=(self.scope,pair_text(self.pair),self.side,self.order_type.currentData()):
            self.refresh_ticket()
            return
        quote,message=(None,"Current price unavailable.") if error or result is None else result
        try:
            if not isinstance(quote,OrderQuote) or (quote.network,quote.account,quote.base,quote.quote,quote.side)!=(
                    *self.scope,*pair_text(self.pair),self.side):
                raise WalletOperationError(message or "Quote scope changed.")
            exact=quote.exact_limit()
            self.order_quote=quote
            if self.order_type.currentData()=="limit":
                if self.price.text()==request[4]:
                    self.auto_limit=exact
                    self.price.setText(exact)
                    self.quote_status.setText(f"Current {'ask' if self.side=='buy' else 'bid'} copied · fixed limit.")
                else:
                    self.quote_status.setText("Price changed while reading; manual limit preserved.")
            else:
                def display(ratio):
                    return f"{Decimal(ratio[0])/Decimal(ratio[1]):.10g}" if ratio else "unavailable"
                self.quote_status.setText(f"Bid {display(quote.bid_ratio)} · Ask {display(quote.ask_ratio)}"
                                          f"\nCurrent {'ask' if self.side=='buy' else 'bid'} {exact} · 30s validity")
        except WalletOperationError as exc:
            self.order_quote=None
            self.quote_status.setText(str(exc))
        self.refresh_ticket()

    def terms(self):
        if not self.pair:
            raise ValueError
        qty = amount(self.quantity.text().strip())
        price = self.price.text().strip()
        if self.order_type.currentData()=="market":
            q=self.order_quote
            if q is None or (q.network,q.account,q.base,q.quote,q.side)!=(*self.scope,*pair_text(self.pair),self.side):
                raise WalletOperationError("Refresh the current-market quote.")
            return format(qty,"f"),market_intent(q,format(qty,"f"),self.slippage.currentData())
        order_price(price)
        return format(qty, "f"), price

    def refresh_ticket(self, *_):
        valid = False
        reason="Choose a market."
        self.estimate.setText("Order value —")
        if self.pair:
            try:
                qty, price = self.terms()
                if self.order_type.currentData()=="market":
                    bound_label="Max spend" if self.side=="buy" else "Min receive"
                    self.estimate.setText(f"{bound_label} {format(price.quote_bound,'f')} {self.pair[1].code}")
                else:
                    exact=order_price(price)
                    self.estimate.setText(f"Limit value {(Decimal(qty)*exact.n/Decimal(exact.d)):.10g} {self.pair[1].code}")
                valid = True
                reason=""
            except WalletOperationError as exc:
                reason=str(exc)
                if not self.quantity.text().strip():
                    reason="Enter the quantity to buy or sell."
                elif self.order_type.currentData()=="limit" and not self.price.text().strip():
                    reason="Enter a limit price or use the current bid/ask."
            except (ValueError, InvalidOperation, ArithmeticError):
                reason="Enter a valid quantity and price."
        if self.order_type.currentData()=="market" and self.order_quote is not None:
            try:
                self.order_quote.validate()
            except WalletOperationError:
                self.order_quote=None
                self.quote_status.setText("Market price expired. Refresh before placement.")
                valid=False
                reason="Market price expired. Refresh before placing."
        self.current_price.setEnabled(bool(self.pair and self.current() and self.quote_request is None and not self.runner.busy))
        rows, observed = current_balances(self.controller, self.bot, self.scope)
        if self.pair:
            exacts = pair_text(self.pair)
            text=("Observed balances\n" +
                "\n".join(f"{a.code}: {balance_display(rows, exact)}"
                          for a, exact in zip(self.pair, exacts)) +
                "\nNot spendable · checked before placement.")
            if self.balance.text()!=text:
                self.balance.setText(text)
            self.balance.setToolTip(pair_tooltip(self.pair))
        else:
            self.balance.setText("Observed wallet balance —")
            self.balance.setToolTip("")
        # Word-wrapped balance evidence must not be truncated by the splitter.
        # Re-evaluate when the user resizes a dock or changes font metrics.
        width=max(155,self.balance.width())
        height=max(self.balance.minimumSizeHint().height(),self.balance.heightForWidth(width))
        if self.balance.minimumHeight()!=height:
            self.balance.setMinimumHeight(height)
        online=self.current()
        signer=getattr(self.controller,"signing_session",None)
        permit=getattr(signer,"permits_manual_order",None)
        local=bool(callable(permit) and permit(*self.scope))
        pending=False
        journal_error=""
        if online:
            try:
                from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
                pending=self.scope in PendingOperationJournal()
            except WalletOperationError as exc:
                journal_error=str(exc)
        if not online:
            reason="This wallet session is offline or no longer active."
        elif journal_error:
            reason=journal_error
        elif pending:
            reason="An outstanding transaction must be checked before another order."
        elif not local:
            reason=("Enable trading for this Mainnet wallet."
                    if self.scope[0]=="mainnet" else "Enable trading for this wallet.")
        elif self.quote_request is not None and self.order_type.currentData()=="market":
            reason="Reading the current market price…"
        busy=self.runner.busy
        self.review.setText("Checking ledger…" if busy and self._checking else "Submitting…" if busy
                            else f"Place {self.order_type.currentData()} {self.side}")
        self.review.setEnabled(valid and online and local and not pending and not journal_error and not busy)
        for control in (self.buy,self.sell,self.order_type,self.quantity,self.price,self.slippage):
            control.setEnabled(not busy)
        status_message(self.blocker,reason,"unavailable" if (journal_error or pending or not online) else "idle")
        self.blocker.setVisible(bool(reason) and not busy)
        self.review.setToolTip(reason or "Submit the exact order; current balances, fees and reserves are checked.")
        self.mode.setText(f"{self.scope[0].capitalize()} · {'Trading enabled' if local else 'Watch-only'}")
        self.enable_trading.setVisible(online and not local and not busy and callable(getattr(self.controller,"authorize_manual_trading",None)))
        self.pending_check.setVisible(online and pending and not busy)
        self.pending_check.setEnabled(online and pending and not busy)

    def enable_trading_here(self):
        authorize=getattr(self.controller,"authorize_manual_trading",None)
        if not self.current() or self.runner.busy or not callable(authorize):
            return
        authorize()
        if self.current():
            self.refresh_ticket()

    def open_pending(self):
        if not self.current() or self.runner.busy:
            return
        self._checking=True
        self.status.clear()
        self.status.hide()
        if self.runner.check():
            self.refresh_ticket()
        else:
            self._checking=False

    def use_price(self, pair, price):
        if (not self.runner.busy and pair == self.pair and self.current()
                and self.order_type.currentData()=="limit"):
            self.auto_limit=None
            self.price.setText(str(price))

    def open_review(self):
        """The explicit Place click starts background execution, not a receipt dialog."""
        self.refresh_ticket()
        if not self.review.isEnabled():
            return
        try:
            qty,price=self.terms()
        except (ValueError,InvalidOperation,ArithmeticError) as exc:
            status_message(self.status,str(exc) or self.blocker.text(),"unavailable")
            self.status.show()
            return
        self.status.clear()
        self.status.hide()
        self._checking=False
        self._submitted_key=(self.pair,self.side,self.order_type.currentData(),self.quantity.text())
        base,quote=pair_text(self.pair)
        started=(self.runner.start(intent=price) if self.order_type.currentData()=="market"
                 else self.runner.start(terms=(self.side,base,quote,qty,price)))
        if started:
            self.refresh_ticket()
        else:
            self._submitted_key=None

    def order_finished(self,result):
        checking=self._checking
        self._checking=False
        sent=self._submitted_key
        self._submitted_key=None
        if not self.current():
            return
        if (not checking and result.state=="CONFIRMED" and sent==
                (self.pair,self.side,self.order_type.currentData(),self.quantity.text())):
            self.quantity.clear()
        if result.error:
            status_message(self.status,result.error,"unavailable")
            self.status.show()
        else:
            self.status.clear()
            self.status.hide()
        self.refresh_ticket()


class RecentTrades(QFrame):
    """Bounded exact-pair market tape; no claims about aggressor or settlement."""
    def __init__(self, parent, controller, *, reader=recent_trades):
        super().__init__(parent)
        self.controller, self.bot = controller, controller.bot
        self.scope = (controller.network, controller.account_id)
        self.pair = None
        self.last_observation=None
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
        self.table = table(["UTC", "Price", "Base", "Quote", "Provider side"])
        self.table.setAccessibleName("Recent exact-market trade prints")
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setMinimumSectionSize(65)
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
            self.last_observation=None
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
            self.last_observation=None
            fill(self.table, [])
            self.status.setText("Offline or no active market.")
            return
        if self.query.busy and not replace:
            return
        base, quote = pair_text(self.pair)
        self.status.setText("Reading public recent trades…" if self.last_observation is None else "Refreshing · previous observed market prints")
        self.query.submit(lambda: self.reader(self.scope[0], base, quote, limit=30))

    def complete(self, report, error):
        if not self.current() or not self.pair:
            fill(self.table, [])
            self.status.setText("No current market observation.")
            return
        expected = pair_key(self.pair)
        if error or report is None:
            if self.last_observation is None:
                fill(self.table, [])
                self.status.setText("Recent trades unavailable · refresh to retry.")
            else:
                self.status.setText("Refresh unavailable · previous verified prints, not current.")
            return
        if report.network != self.scope[0] or (*report.base, *report.quote) != expected:
            self.last_observation=None
            fill(self.table, [])
            self.status.setText("Recent trades unavailable · market scope mismatch.")
            return
        age = int(datetime.now(timezone.utc).timestamp()) - report.observed_at
        if not 0 <= age <= 120:
            self.last_observation=None
            fill(self.table, [])
            self.status.setText("Recent trade observation stale.")
            return
        self.last_observation=report
        fill(self.table, [(utc(p.closed_at),p.observed_price,p.base_amount,p.quote_amount,p.provider_side) for p in report.trades])
        for row in range(self.table.rowCount()):
            for col in (1,2,3):
                self.table.item(row,col).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status.setText(f"Horizon ledger {report.ledger} · {len(report.trades)} recent prints · provider side, not aggressor.")


class BotActivity(QFrame):
    """Read-only current bot state, with a direct stop and existing monitoring route."""
    def __init__(self,parent,controller):
        super().__init__(parent)
        self.controller,self.bot=controller,controller.bot
        self.scope=(controller.network,controller.account_id)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(8,6,8,6)
        row=QHBoxLayout()
        self.state=label("Bot status","workspaceChip")
        self.state.setAccessibleName("Current bot state")
        self.mode=label("Research only")
        row.addWidget(self.state)
        row.addWidget(self.mode,1)
        self.stop=secondary("Stop bot",self.stop_bot)
        row.addWidget(self.stop)
        self.monitor=secondary("Execution monitor…",self.open_monitor)
        row.addWidget(self.monitor)
        layout.addLayout(row)
        self.message=label("No current bot activity")
        self.error=label("")
        layout.addWidget(self.message)
        layout.addWidget(self.error)
        layout.addStretch()
        self.timer=QTimer(self)
        self.timer.timeout.connect(lambda:self.refresh() if self.isVisible() else None)
        self.timer.start(1000)
        self.refresh()

    def current(self):
        return (self.controller.bot is self.bot and
                (self.controller.network,self.controller.account_id)==self.scope)

    def refresh(self):
        current=self.current()
        if not current:
            self.state.setText("Session retired")
            self.mode.setText("Unavailable")
            self.message.clear()
            self.error.clear()
        else:
            msg=getattr(self.controller,"server_msg",{}).copy()
            self.state.setText(str(msg.get("status","Unavailable")))
            self.mode.setText("Authorized bot" if getattr(self.bot,"automation",False) else "Research only")
            self.message.setText(str(msg.get("message","")))
            self.error.setText(str(msg.get("error","")))
        self.stop.setEnabled(current and getattr(self.bot,"running",False)
                             and callable(getattr(self.controller,"stop_bot",None)))
        self.monitor.setEnabled(current and hasattr(self.bot,"records"))

    def stop_bot(self):
        if (self.current() and getattr(self.bot,"running",False)
                and callable(getattr(self.controller,"stop_bot",None))):
            self.controller.stop_bot()
        self.refresh()

    def open_monitor(self):
        if self.current() and hasattr(self.bot,"records"):
            from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog
            dialog=ExecutionMonitorDialog(self,self.controller)
            dialog.exec()
            dialog.deleteLater()
