"""Original order book, asynchronous exact-pair observations."""
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
import json
from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame,QHBoxLayout,QVBoxLayout,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QDialog,QPlainTextEdit
from src.modules.frames.workspace_ui import style_layout, header, label, secondary, status_message, LatestQuery, asset_identity


def levels(payload, key):
    raw=payload.get(key)
    if not isinstance(raw,list) or len(raw)>20:
        raise ValueError("Invalid book levels")
    result=[]
    for row in raw:
        price,amount=Decimal(str(row["price"])),Decimal(str(row["amount"]))
        if not price.is_finite() or price<=0 or not amount.is_finite() or amount<=0:
            raise ValueError("Invalid price or amount")
        result.append((price,amount))
    return result


class OrderBookFrame(QFrame):
    price_selected=Signal(object,object)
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
            layout.setContentsMargins(8,8,8,8)
            layout.addWidget(label("Market depth","sectionTitle"))
            layout.addWidget(label("Public SDEX levels · not executable quotes."))
        else:
            header(layout,"Order book","Current public bid and ask levels · informational price evidence, not an executable quote.")
        toolbar=QHBoxLayout()
        self.pair_selector=QComboBox()
        if not embedded:
            toolbar.addWidget(self.pair_selector,1)
        else:
            self.pair_selector.hide()
        if not embedded:
            toolbar.addWidget(secondary("Markets…",self._choose_market))
        toolbar.addWidget(secondary("Refresh",self._fetch_orderbook))
        if not embedded:
            toolbar.addWidget(secondary("Limit buy…",lambda:self._limit("buy")))
            toolbar.addWidget(secondary("Limit sell…",lambda:self._limit("sell")))
        else:
            toolbar.addWidget(label("Click a price to fill ticket"))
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
        for name,side in (("Bids","bids"),("Asks","asks")):
            col=QVBoxLayout()
            col.addWidget(label(name,"workspaceSubtitle"))
            table=QTableWidget(0,3)
            table.setHorizontalHeaderLabels(["Price","Amount","Cum."])
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setAlternatingRowColors(True)
            table.setStyleSheet("QTableWidget { background:#101D2D; alternate-background-color:#142337; color:#DCE8F5; }")
            table.verticalHeader().setDefaultSectionSize(22 if embedded else 29)
            table.setMinimumHeight(100)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.cellDoubleClicked.connect(lambda r,c,t=table:self._show_order_details(t.item(r,0).data(Qt.UserRole)))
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

    def _on_pair_changed(self):
        self.query.invalidate()
        self.bids_table.setRowCount(0)
        self.asks_table.setRowCount(0)
        self._clear_metrics()
        self.orderbook_data={}
        self.observed_at=None
        self._fetch_orderbook()

    def _fetch_orderbook(self):
        pair=self.pair_selector.currentData()
        if not self._current():
            self.query.invalidate()
            self._clear_metrics()
            self.bids_table.setRowCount(0)
            self.asks_table.setRowCount(0)
            self.orderbook_data={}
            status_message(self.status_label,"Offline or retired session · no market read.","idle")
            return
        if not pair:
            status_message(self.status_label,"No issuer-qualified market selected.","idle")
            return
        base,quote=pair
        server=self.server
        status_message(self.status_label,"Fetching public order book…","loading")
        self.query.submit(lambda: server.orderbook(selling=base,buying=quote).limit(20).call())

    def _complete(self,payload,error):
        if not self._current() or not self.pair_selector.currentData():
            return
        try:
            if error or not isinstance(payload,dict):
                raise ValueError
            base,quote=self.pair_selector.currentData()
            expected=lambda asset:"XLM" if asset.is_native() else f"{asset.code}:{asset.issuer}"
            if asset_identity(payload.get("base"))!=expected(base) or asset_identity(payload.get("counter"))!=expected(quote):
                raise ValueError("Order book market mismatch")
            bids,asks=levels(payload,"bids"),levels(payload,"asks")
            self._populate_table(self.bids_table,bids,True)
            self._populate_table(self.asks_table,asks,False)
            self.orderbook_data=payload
            self.observed_at=datetime.now(timezone.utc)
            bid=max((p for p,_ in bids),default=None)
            ask=min((p for p,_ in asks),default=None)
            self.bid_label.setText(f"Best bid {bid}" if bid is not None else "Best bid —")
            self.ask_label.setText(f"Best ask {ask}" if ask is not None else "Best ask —")
            if bid is not None and ask is not None:
                if ask<bid:
                    self.spread_label.setText("Crossed book · review required")
                else:
                    self.spread_label.setText(f"Spread {(ask-bid)/bid*100:.4f}%")
            else:
                self.spread_label.setText("No two-sided spread available")
            status_message(self.status_label,f"{len(bids)} bids / {len(asks)} asks · {datetime.now(timezone.utc):%H:%M:%S} UTC","ready")
        except (ValueError,TypeError,KeyError,InvalidOperation,ArithmeticError):
            self._clear_metrics()
            self.bids_table.setRowCount(0)
            self.asks_table.setRowCount(0)
            self.orderbook_data={}
            status_message(self.status_label,"Order book unavailable. Refresh to retry.","unavailable")

    def _populate_table(self,table,entries,is_bid=False):
        entries=sorted(entries,reverse=is_bid,key=lambda item:item[0])
        table.setRowCount(len(entries))
        acc=Decimal(0)
        total=sum((amount for _,amount in entries),Decimal(0))
        for i,(price,amount) in enumerate(entries):
            acc+=amount
            for j,value in enumerate((price,amount,acc)):
                item=QTableWidgetItem(str(value))
                item.setForeground(QColor("#69E8D1" if is_bid else "#F3A0A0"))
                if j==2 and total>0:
                    shade=QColor("#235A56" if is_bid else "#673747")
                    shade.setAlpha(35+int(135*acc/total))
                    item.setBackground(shade)
                    item.setToolTip("Cumulative provider amount on this side of the visible book")
                if j==0:
                    item.setData(Qt.UserRole,{"price":str(price),"amount":str(amount)})
                table.setItem(i,j,item)

    def _select_price(self,table,row):
        item=table.item(row,0)
        if (self._current() and not self.spread_label.text().startswith("Crossed book")
                and self.status_label.property("state")=="ready" and item is not None
                and self.observed_at is not None and 0 <= (datetime.now(timezone.utc)-self.observed_at).total_seconds() <= 120):
            entry=item.data(Qt.UserRole)
            if entry:
                self.price_selected.emit(self.pair_selector.currentData(),entry["price"])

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

