"""Original order book, asynchronous exact-pair observations."""
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
import json
from stellarbot_app.market_labels import pair_key, pair_labels, pair_tooltip
from PySide6.QtCore import QTimer, Qt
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
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.server=self.bot.server
        self.orderbook_data={}
        layout=style_layout(self)
        header(layout,"Order book","Current public bid and ask levels · informational price evidence, not an executable quote.")
        toolbar=QHBoxLayout()
        self.pair_selector=QComboBox()
        toolbar.addWidget(self.pair_selector,1)
        toolbar.addWidget(secondary("Refresh",self._fetch_orderbook))
        layout.addLayout(toolbar)
        self.spread_label=label("Spread unavailable","workspaceChip")
        layout.addWidget(self.spread_label)
        sides=QHBoxLayout()
        for name,side in (("Bids","bids"),("Asks","asks")):
            col=QVBoxLayout()
            col.addWidget(label(name,"sectionTitle"))
            table=QTableWidget(0,3)
            table.setHorizontalHeaderLabels(["Price","Provider amount","Cumulative amount"])
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setAlternatingRowColors(True)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.cellDoubleClicked.connect(lambda r,c,t=table:self._show_order_details(t.item(r,0).data(Qt.UserRole)))
            col.addWidget(table)
            sides.addLayout(col,1)
            setattr(self,side+"_table",table)
        layout.addLayout(sides,1)
        self.status_label=label("Select a market","workspaceStatus")
        layout.addWidget(self.status_label)
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self._load_pairs()
        self.pair_selector.currentIndexChanged.connect(self._on_pair_changed)
        self._fetch_orderbook()
        self.refresh_timer=QTimer(self)
        self.refresh_timer.timeout.connect(self._fetch_orderbook)
        self.refresh_timer.start(15000)

    def _load_pairs(self):
        self.pair_selector.clear()
        pairs=self.bot._create_trading_pairs()
        labels=pair_labels(pairs)
        for pair in pairs:
            self.pair_selector.addItem(labels[pair_key(pair)],pair)
            self.pair_selector.setItemData(self.pair_selector.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)

    def _on_pair_changed(self):
        self.bids_table.setRowCount(0)
        self.asks_table.setRowCount(0)
        self.spread_label.setText("Spread unavailable")
        self._fetch_orderbook()

    def _fetch_orderbook(self):
        pair=self.pair_selector.currentData()
        if not pair:
            status_message(self.status_label,"No issuer-qualified market selected.","idle")
            return
        base,quote=pair
        server=self.server
        status_message(self.status_label,"Fetching public order book…","loading")
        self.query.submit(lambda: server.orderbook(selling=base,buying=quote).limit(20).call())

    def _complete(self,payload,error):
        if self.controller.bot is not self.bot:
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
            if bids and asks:
                bid=max(p for p,_ in bids)
                ask=min(p for p,_ in asks)
                if ask<bid:
                    self.spread_label.setText("Crossed book · review required")
                else:
                    self.spread_label.setText(f"Best bid {bid} · best ask {ask} · spread {(ask-bid)/bid*100:.4f}%")
            else:
                self.spread_label.setText("No two-sided spread available")
            status_message(self.status_label,f"{len(bids)} bids / {len(asks)} asks · {datetime.now(timezone.utc):%H:%M:%S} UTC","ready")
        except (ValueError,TypeError,KeyError,InvalidOperation,ArithmeticError):
            self.spread_label.setText("Spread unavailable")
            self.bids_table.setRowCount(0)
            self.asks_table.setRowCount(0)
            self.orderbook_data={}
            status_message(self.status_label,"Order book unavailable. Refresh to retry.","unavailable")

    def _populate_table(self,table,entries,is_bid=False):
        entries=sorted(entries,reverse=is_bid,key=lambda item:item[0])
        table.setRowCount(len(entries))
        acc=Decimal(0)
        for i,(price,amount) in enumerate(entries):
            acc+=amount
            for j,value in enumerate((price,amount,acc)):
                item=QTableWidgetItem(str(value))
                item.setForeground(QColor("#69E8D1" if is_bid else "#F3A0A0"))
                if j==0:
                    item.setData(Qt.UserRole,{"price":str(price),"amount":str(amount)})
                table.setItem(i,j,item)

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
