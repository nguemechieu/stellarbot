"""Existing DEX candle frame using the validated Horizon candle importer."""
from datetime import datetime, timezone
import json
import pandas as pd
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout,QFrame,QComboBox,QCheckBox,QScrollArea,QMenu
from src.modules.frames.chart_canvas import MarketCanvas
from src.modules.frames.workspace_ui import style_layout,label,secondary,status_message,LatestQuery
from stellar_sdk import Asset
from stellarbot_app.market_data import acquire_history
from stellarbot_app.workspace_preferences import WorkspacePreferences


class DexTradingChart(QFrame):
    data_ready=Signal(object)

    def __init__(self,parent=None,controller=None,pair=None,*,embedded_ticket=False):
        super().__init__(parent)
        self.controller=controller
        self.embedded_ticket=embedded_ticket
        self.bot=controller.bot
        self.preferences=WorkspacePreferences.from_controller(controller)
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
        self.timer.timeout.connect(lambda: self._refresh_data() if self.isVisible() and not self.query.busy else None)
        self.timer.start(60000)

    def _init_ui(self):
        layout=style_layout(self)
        if self.embedded_ticket:
            layout.setContentsMargins(3,3,3,3)
            layout.setSpacing(3)
        controls=QHBoxLayout()
        self.interval=QComboBox()
        for name,sec in (("5m",300),("15m",900),("1h",3600),("4h",14400),("1d",86400)):
            self.interval.addItem(name,sec)
        self.interval.setCurrentIndex(self.interval.findData(self.preferences.get("candle_interval",3600)))
        self.interval.currentIndexChanged.connect(self._interval_changed)
        controls.addWidget(self.interval)
        refresh=secondary("↻",self._refresh_data)
        refresh.setAccessibleName("Refresh chart data")
        refresh.setToolTip("Refresh completed candle data")
        controls.addWidget(refresh)
        options=secondary("Chart")
        options.setAccessibleName("Chart view controls")
        menu=QMenu(options)
        options.setMenu(menu)
        menu.addAction("Zoom in",lambda:self._zoom_chart(.8))
        menu.addAction("Zoom out",lambda:self._zoom_chart(1.2))
        menu.addAction("Reset zoom",self.canvas.reset_view)
        menu.addAction("Save chart image",self._save_chart)
        controls.addWidget(options)
        self.indicators=QCheckBox("EMA / SMA")
        self.indicators.setChecked(self.preferences.get("indicators",True))
        self.canvas.show_indicators=self.indicators.isChecked()
        self.indicators.toggled.connect(self._toggle_indicators)
        self.volume=QCheckBox("Volume")
        self.volume.setChecked(self.preferences.get("volume",True))
        self.canvas.show_volume=self.volume.isChecked()
        self.volume.toggled.connect(self._toggle_volume)
        controls.addWidget(self.indicators)
        controls.addWidget(self.volume)
        controls.addStretch()
        layout.addLayout(controls)
        if self.embedded_ticket:
            layout.addWidget(self.canvas,1)
        else:
            from src.modules.frames.dex_terminal_panels import OrderTicket
            work=QHBoxLayout()
            work.addWidget(self.canvas,1)
            order_scroll=QScrollArea(self)
            order_scroll.setWidgetResizable(True)
            order_scroll.setMinimumWidth(245)
            order_scroll.setMaximumWidth(365)
            self.order_ticket=OrderTicket(order_scroll,self.controller,self.bot)
            self.order_ticket.set_market((self.base_asset,self.counter_asset) if self.counter_asset is not None else None)
            self.amount_entry=self.order_ticket.quantity
            self.price_entry=self.order_ticket.price
            self.buy_btn=self.order_ticket.buy
            self.sell_btn=self.order_ticket.sell
            self.review_status=self.order_ticket.status
            order_scroll.setWidget(self.order_ticket)
            work.addWidget(order_scroll)
            layout.addLayout(work,1)
        self.status_label=label("Awaiting completed candles","workspaceStatus")
        layout.addWidget(self.status_label)

    def _save(self,key,value):
        if (self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==
                (self.preferences.network,self.preferences.account)):
            self.preferences.set(key,value)

    def _toggle_indicators(self, enabled):
        self._save("indicators",enabled)
        self.canvas.show_indicators=enabled
        self.canvas.update()

    def _toggle_volume(self, enabled):
        self._save("volume",enabled)
        self.canvas.show_volume=enabled
        self.canvas.update()

    def _interval_changed(self):
        self._save("candle_interval",self.interval.currentData())
        self.query.invalidate()
        self.df=pd.DataFrame()
        self.canvas.set_frame(self.df)
        self.data_ready.emit(self.df.copy())
        self._refresh_data()

    def _refresh_data(self):
        if self.controller.bot is not self.bot:
            return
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
        # Compatibility entry point uses the same side/type/bounds as the desk.
        if not self.embedded_ticket:
            self.order_ticket.set_side(side)
            self.order_ticket.open_review()

    def _zoom_chart(self,factor):
        self.canvas.zoom(factor)

    def _save_chart(self):
        if self.canvas.save_dialog():
            status_message(self.status_label,"Chart saved.","ready")

