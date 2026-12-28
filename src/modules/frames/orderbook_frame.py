"""Original order book, asynchronous exact-pair observations."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from stellarbot_app.market_watchlist import _asset_row, _as_decimal, pair_text
from stellarbot_app.wallet_operations import _price, WalletOperationError
from datetime import datetime, timezone
import json
import re
from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame,QHBoxLayout,QVBoxLayout,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QDialog,QPlainTextEdit
from src.modules.frames.workspace_ui import style_layout, header, label, secondary, status_message, LatestQuery


def levels(payload, key):
    """Use Horizon's precise rational price, not its rounded 7-place string."""
    raw=payload.get(key)
    if not isinstance(raw,list) or len(raw)>20:
        raise ValueError("Invalid book levels")
    result=[]
    for row in raw:
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,12})?",row[k]) for k in ("price","amount")):
            raise ValueError("Invalid level fields")
        rounded,amount=Decimal(row["price"]),Decimal(row["amount"])
        if not rounded.is_finite() or rounded<0 or not amount.is_finite() or amount<0:
            raise ValueError("Invalid price or amount")
        ratio=row.get("price_r")
        if ratio is not None:
            if not isinstance(ratio,dict):
                raise ValueError("Invalid exact price")
            n,d=ratio.get("n"),ratio.get("d")
            if type(n) is not int or type(d) is not int or not 0<n<2**31 or not 0<d<2**31:
                raise ValueError("Invalid exact price")
            price=Fraction(n,d)
            # The response's displayed decimal may round to zero. Reject a
            # contradicting decimal rather than allowing it to override price_r.
            if abs(price-Fraction(rounded))>Fraction(1,10**7):
                raise ValueError("Conflicting price evidence")
        else:
            # Older clients/fixtures may only expose a decimal.
            if rounded<=0:
                raise ValueError("Missing exact positive price")
            price=Fraction(rounded)
        if amount>0:
            result.append((price,amount))
    return result


def price_text(price):
    return format(_as_decimal(price),".12g")


def ticket_price(price):
    """Do not silently round a rational into an order instruction."""
    decimal=_as_decimal(price)
    if Fraction(decimal)!=price:
        return None
    raw=format(decimal,"f")
    if "." in raw:
        raw=raw.rstrip("0").rstrip(".")
    try:
        _price(raw)
    except WalletOperationError:
        return None
    return raw


class OrderBookFrame(QFrame):
    price_selected=Signal(object,object)
    observation_changed=Signal()
    def __init__(self,parent=None,controller=None,*,embedded=False):
        super().__init__(parent)
        self.controller=controller
        self.embedded=embedded
        self.bot=controller.bot
        self.scope=(controller.network,controller.account_id)
        self.server=self.bot.server
        self.orderbook_data={}
        self.observed_at=None
        layout=style_layout(self)
        if embedded:
            layout.setContentsMargins(6,5,6,5)
            layout.setSpacing(4)
        else:
            header(layout,"Order book","Current public bid and ask levels · informational price evidence, not an executable quote.")
        toolbar=QHBoxLayout()
        toolbar.setSpacing(4)
        if embedded:
            heading=label("ORDER BOOK","dexPanelTitle")
            heading.setToolTip("Horizon public liquidity; not an executable quote. Select a supported exact price to fill the ticket.")
            toolbar.addWidget(heading,1)
        self.pair_selector=QComboBox()
        if not embedded:
            toolbar.addWidget(self.pair_selector,1)
        else:
            self.pair_selector.hide()
        if not embedded:
            toolbar.addWidget(secondary("Markets…",self._choose_market))
        self.refresh_button=secondary("Refresh",self._fetch_orderbook)
        toolbar.addWidget(self.refresh_button)
        if not embedded:
            toolbar.addWidget(secondary("Limit buy…",lambda:self._limit("buy")))
            toolbar.addWidget(secondary("Limit sell…",lambda:self._limit("sell")))
        else:
            self.refresh_button.setToolTip("Refresh Horizon order book. Select a current supported price to fill the ticket only.")
        layout.addLayout(toolbar)
        metrics=QVBoxLayout() if embedded else QHBoxLayout()
        self.bid_label=label("Best bid —","workspaceChip")
        self.ask_label=label("Best ask —","workspaceChip")
        self.spread_label=label("Spread —","workspaceChip")
        if embedded:
            top_metrics=QHBoxLayout()
            top_metrics.addWidget(self.bid_label,1)
            top_metrics.addWidget(self.ask_label,1)
            metrics.addLayout(top_metrics)
            metrics.addWidget(self.spread_label)
        else:
            for metric in (self.bid_label,self.ask_label,self.spread_label):
                metrics.addWidget(metric)
        layout.addLayout(metrics)
        sides=QVBoxLayout() if embedded else QHBoxLayout()
        if embedded:
            sides.setSpacing(3)
        for name,side in (("Bids","bids"),("Asks","asks")):
            col=QVBoxLayout()
            if embedded:
                col.setSpacing(2)
            col.addWidget(label(name,"workspaceSubtitle"))
            table=QTableWidget(0,3)
            table.setHorizontalHeaderLabels(["Price","Size","Cum."])
            table.horizontalHeaderItem(1).setToolTip("Horizon reported amount; no cross-side unit conversion")
            table.horizontalHeaderItem(2).setToolTip("Cumulative amount within this side only")
            table.setAccessibleName(f"{name} order book levels")
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setAlternatingRowColors(True)
            table.setStyleSheet("QTableWidget { background:#101D2D; alternate-background-color:#142337; color:#DCE8F5; }")
            table.verticalHeader().setDefaultSectionSize(20 if embedded else 29)
            if embedded:
                table.horizontalHeader().setStyleSheet("QHeaderView::section { padding:3px; }")
            table.setMinimumHeight(95 if embedded else 100)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.cellDoubleClicked.connect(lambda r,c,t=table:self._show_order_details(t.item(r,0).data(Qt.UserRole) if t.item(r,0) is not None else None))
            if embedded:
                table.cellClicked.connect(lambda r,c,t=table:self._select_price(t,r))
            col.addWidget(table)
            sides.addLayout(col,1)
            setattr(self,side+"_table",table)
        layout.addLayout(sides,1)
        self.status_label=label("Select a market","workspaceStatus")
        layout.addWidget(self.status_label)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        if not embedded:
            self._load_pairs()
        self.pair_selector.currentIndexChanged.connect(self._on_pair_changed)
        if not embedded:
            self._fetch_orderbook()
        self.refresh_timer=QTimer(self)
        self.refresh_timer.timeout.connect(lambda:self._fetch_orderbook() if self.isVisible() and not self.query.busy else None)
        self.refresh_timer.start(15000)

    def _current(self):
        return (self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==self.scope
                and not getattr(self.controller,"offline",False))

    def _limit(self,side):
        pair=self.pair_selector.currentData()
        if not pair or not self._current():
            status_message(self.status_label,"Select an online issuer-qualified market first.","unavailable")
            return
        from stellarbot_app.wallet_operations import asset_text
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,side,first=asset_text(pair[0]),second=asset_text(pair[1]))
        dialog.exec()
        dialog.deleteLater()

    def _choose_market(self):
        from stellarbot_app.market_watchlist import terminal_pairs
        from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
        catalog=terminal_pairs(self.bot._create_trading_pairs())
        dialog=MarketWatchlistDialog(self,self.controller,catalog)
        if dialog.exec()==QDialog.DialogCode.Accepted and dialog.chosen_market:
            selected=dialog.chosen_market
            pairs=[self.pair_selector.itemData(i) for i in range(self.pair_selector.count())]
            if selected not in pairs:
                pairs.append(selected)
            names=pair_labels(pairs)
            self.pair_selector.blockSignals(True)
            self.pair_selector.clear()
            for pair in pairs:
                self.pair_selector.addItem(names[pair_key(pair)],pair)
                self.pair_selector.setItemData(self.pair_selector.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)
            self.pair_selector.setCurrentIndex(pairs.index(selected))
            self.pair_selector.blockSignals(False)
            self._on_pair_changed()
        dialog.deleteLater()

    def _load_pairs(self):
        self.pair_selector.clear()
        pairs=self.bot._create_trading_pairs()
        labels=pair_labels(pairs)
        for pair in pairs:
            self.pair_selector.addItem(labels[pair_key(pair)],pair)
            self.pair_selector.setItemData(self.pair_selector.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)

    def set_market(self,pair):
        """Bind an embedded book to the exact active chart market."""
        if not self.embedded or pair==self.pair_selector.currentData():
            return
        self.pair_selector.blockSignals(True)
        self.pair_selector.clear()
        if pair:
            self.pair_selector.addItem(f"{pair[0].code}/{pair[1].code}",pair)
            self.pair_selector.setItemData(0,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)
        self.pair_selector.blockSignals(False)
        self._on_pair_changed()

    def _clear_metrics(self):
        self.bid_label.setText("Best bid —")
        self.ask_label.setText("Best ask —")
        self.spread_label.setText("Spread —")
        self.observation_changed.emit()

    def _on_pair_changed(self):
        self.query.invalidate()
        self.bids_table.setRowCount(0)
        self.asks_table.setRowCount(0)
        self._clear_metrics()
        self.orderbook_data={}
        self.observed_at=None
        self._fetch_orderbook(replace=True)

    def _fetch_orderbook(self, *, replace=False):
        pair=self.pair_selector.currentData()
        if not self._current():
            self.query.invalidate()
            self._clear_metrics()
            self.bids_table.setRowCount(0)
            self.asks_table.setRowCount(0)
            self.orderbook_data={}
            self.observed_at=None
            status_message(self.status_label,"Offline or retired session · no market read.","idle")
            self.observation_changed.emit()
            return
        if not pair:
            status_message(self.status_label,"No issuer-qualified market selected.","idle")
            return
        if self.query.busy and not replace:
            return
        base,quote=pair
        server=self.server
        status_message(self.status_label,"Fetching public order book…","loading")
        self.observation_changed.emit()
        self.query.submit(lambda: server.orderbook(selling=base,buying=quote).limit(20).call())

    def _complete(self,payload,error):
        if not self._current() or not self.pair_selector.currentData():
            return
        try:
            if error or not isinstance(payload,dict):
                raise ValueError
            base,quote=self.pair_selector.currentData()
            if (_asset_row(payload.get("base")),_asset_row(payload.get("counter")))!=pair_text((base,quote)):
                raise ValueError("Order book market mismatch")
            bids,asks=levels(payload,"bids"),levels(payload,"asks")
            self._populate_table(self.bids_table,bids,True)
            self._populate_table(self.asks_table,asks,False)
            self.orderbook_data=payload
            self.observed_at=datetime.now(timezone.utc)
            bid=max((p for p,_ in bids),default=None)
            ask=min((p for p,_ in asks),default=None)
            self.bid_label.setText(f"Best bid {price_text(bid)}" if bid is not None else "Best bid —")
            self.ask_label.setText(f"Best ask {price_text(ask)}" if ask is not None else "Best ask —")
            if bid is not None and ask is not None:
                if ask<bid:
                    self.spread_label.setText("Crossed book · review required")
                else:
                    self.spread_label.setText(f"Spread {_as_decimal((ask-bid)/bid*100):.4f}%")
            else:
                self.spread_label.setText("No two-sided spread available")
            status_message(self.status_label,
                f"{len(bids)} bids / {len(asks)} asks · received {self.observed_at:%H:%M:%S} UTC"
                if bids or asks else "Verified empty order book · no live offers","ready")
        except (ValueError,TypeError,KeyError,InvalidOperation,ArithmeticError):
            if self.observed_at is None:
                self._clear_metrics()
                self.bids_table.setRowCount(0)
                self.asks_table.setRowCount(0)
                self.orderbook_data={}
                status_message(self.status_label,"Order book unavailable. Refresh to retry.","unavailable")
            else:
                status_message(self.status_label,f"Refresh unavailable · last observed {self.observed_at:%H:%M:%S} UTC · price selection disabled.","unavailable")
        self.observation_changed.emit()

    def _populate_table(self,table,entries,is_bid=False):
        entries=sorted(entries,reverse=is_bid,key=lambda item:item[0])
        table.setRowCount(len(entries))
        acc=Decimal(0)
        total=sum((amount for _,amount in entries),Decimal(0))
        for i,(price,amount) in enumerate(entries):
            acc+=amount
            for j,value in enumerate((price_text(price),amount,acc)):
                item=QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                item.setForeground(QColor("#69E8D1" if is_bid else "#F3A0A0"))
                if j==2 and total>0:
                    shade=QColor("#235A56" if is_bid else "#673747")
                    shade.setAlpha(35+int(135*acc/total))
                    item.setBackground(shade)
                    item.setToolTip("Cumulative provider amount on this side of the visible book")
                if j==0:
                    exact=f"{price.numerator}/{price.denominator}"
                    select=ticket_price(price)
                    item.setToolTip(f"Exact {exact} · display rounded if necessary" + (" · not a finite supported limit price" if select is None else ""))
                    item.setData(Qt.UserRole,{"price":select,"price_r":exact,"display_price":price_text(price),"amount":str(amount)})
                table.setItem(i,j,item)

    def _select_price(self,table,row):
        item=table.item(row,0)
        if (self._current() and not self.spread_label.text().startswith("Crossed book")
                and self.status_label.property("state")=="ready" and item is not None
                and self.observed_at is not None and 0 <= (datetime.now(timezone.utc)-self.observed_at).total_seconds() <= 120):
            entry=item.data(Qt.UserRole)
            if entry and entry["price"] is not None:
                self.price_selected.emit(self.pair_selector.currentData(),entry["price"])
            elif entry:
                status_message(self.status_label,"Exact rational price is not a supported decimal limit. Enter your own limit; no order changed.","ready")

    def _show_order_details(self,entry):
        if not entry:
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("Order book level · observed")
        dialog.resize(450,240)
        layout=QVBoxLayout(dialog)
        text=QPlainTextEdit(json.dumps(entry,indent=2))
        text.setReadOnly(True)
        layout.addWidget(text)
        layout.addWidget(secondary("Close",dialog.close))
        dialog.exec()

