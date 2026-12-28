"""Existing DEX candle frame using the validated Horizon candle importer."""
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
import json
import pandas as pd
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout,QFrame,QPushButton,QLineEdit,QComboBox,QCheckBox
from src.modules.frames.chart_canvas import MarketCanvas
from src.modules.frames.workspace_ui import style_layout,label,secondary,status_message,LatestQuery
from stellar_sdk import Asset
from stellarbot_app.market_data import acquire_history


class DexTradingChart(QFrame):
    data_ready=Signal(object)

    def __init__(self,parent=None,controller=None,pair=None):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.base_asset,self.counter_asset=pair or (Asset.native(),self.bot.buying)
        self.df=pd.DataFrame()
        self.canvas=MarketCanvas(self.df,"candle",self)
        if self.counter_asset is not None:
            self.canvas.market=f"{self.base_asset.code}/{self.counter_asset.code}"
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self._init_ui()
        self._refresh_data()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self._refresh_data)
        self.timer.start(60000)

    def _init_ui(self):
        layout=style_layout(self)
        controls=QHBoxLayout()
        self.interval=QComboBox()
        for name,sec in (("15 minutes",900),("1 hour",3600),("4 hours",14400)):
            self.interval.addItem(name,sec)
        self.interval.setCurrentIndex(1)
        self.interval.currentIndexChanged.connect(self._refresh_data)
        controls.addWidget(self.interval)
        controls.addWidget(secondary("Refresh",self._refresh_data))
        controls.addWidget(secondary("Zoom +",lambda:self._zoom_chart(.8)))
        controls.addWidget(secondary("Zoom −",lambda:self._zoom_chart(1.2)))
        controls.addWidget(secondary("Reset",self.canvas.reset_view))
        controls.addWidget(secondary("Save chart",self._save_chart))
        self.indicators=QCheckBox("EMA / SMA")
        self.indicators.setChecked(True)
        self.indicators.toggled.connect(self._toggle_indicators)
        self.volume=QCheckBox("Volume")
        self.volume.setChecked(True)
        self.volume.toggled.connect(self._toggle_volume)
        controls.addWidget(self.indicators)
        controls.addWidget(self.volume)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.canvas,1)
        ticket=QHBoxLayout()
        self.amount_entry=QLineEdit()
        self.amount_entry.setPlaceholderText("Base amount")
        self.price_entry=QLineEdit()
        self.price_entry.setPlaceholderText("Limit price (quote)")
        self.buy_btn=QPushButton("Review buy")
        self.sell_btn=secondary("Review sell",lambda:self._execute_trade("sell"))
        self.buy_btn.clicked.connect(lambda:self._execute_trade("buy"))
        for widget in (self.amount_entry,self.price_entry,self.buy_btn,self.sell_btn):
            ticket.addWidget(widget)
        layout.addLayout(ticket)
        self.status_label=label("Awaiting completed candles","workspaceStatus")
        layout.addWidget(self.status_label)
        self.review_status=label("Order review only · no signing authority")
        layout.addWidget(self.review_status)

    def _toggle_indicators(self, enabled):
        self.canvas.show_indicators=enabled
        self.canvas.update()

    def _toggle_volume(self, enabled):
        self.canvas.show_volume=enabled
        self.canvas.update()

    def _refresh_data(self):
        if self.counter_asset is None:
            status_message(self.status_label,"Select an exact issuer-qualified market.","idle")
            return
        if self.controller.offline:
            status_message(self.status_label,"Offline workspace test; no external request.","idle")
            return
        interval=self.interval.currentData()
        end=int(datetime.now(timezone.utc).timestamp())//interval*interval
        base={"code":self.base_asset.code,"issuer":self.base_asset.issuer}
        quote={"code":self.counter_asset.code,"issuer":self.counter_asset.issuer}
        network=self.controller.network
        # 48 completed candles. Gaps, pruning or provider errors block rather than fabricate.
        status_message(self.status_label,"Requesting completed, validated candles…","loading")
        self.query.submit(lambda:acquire_history(network,base,quote,interval,end-48*interval,end))

    def _complete(self,result,error):
        if self.controller.bot is not self.bot:
            return
        try:
            if error or result is None or result.dataset is None:
                raise ValueError
            dataset=json.loads(result.dataset)
            frame=pd.DataFrame(dataset["candles"])
            frame["Date"]=pd.to_datetime(frame["open_time"],unit="s",utc=True)
            frame=frame.set_index("Date")
            for col in ("open","high","low","close","volume"):
                frame[col]=pd.to_numeric(frame[col])
            self.df=frame
            self.canvas.set_frame(frame)
            self.data_ready.emit(frame.copy())
            status_message(self.status_label,f"{len(frame)} completed candles · {dataset['interval_seconds']}s · verified Horizon coverage","ready")
        except Exception:
            self.df=pd.DataFrame()
            self.canvas.set_frame(self.df)
            self.data_ready.emit(self.df.copy())
            status_message(self.status_label,"Complete candle coverage unavailable. Change timeframe or refresh.","unavailable")

    def _execute_trade(self,side):
        try:
            amount=Decimal(self.amount_entry.text())
            price=Decimal(self.price_entry.text())
            if not all(v.is_finite() and v>0 for v in (amount,price)) or amount.as_tuple().exponent<-7:
                raise ValueError
        except (InvalidOperation,ValueError):
            self.review_status.setText("Enter a valid positive base amount and limit price.")
            return
        self.review_status.setText(f"{side.upper()} review: {amount} {self.base_asset.code} at {price} {self.counter_asset.code} · estimated notional {amount*price}. Not an executable quote; no order built or submitted.")

    def _zoom_chart(self,factor):
        self.canvas.zoom(factor)

    def _save_chart(self):
        if self.canvas.save_dialog():
            status_message(self.status_label,"Chart saved.","ready")
