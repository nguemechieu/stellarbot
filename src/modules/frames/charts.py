"""Original DEX chart manager, preserving all five chart types and exact pair identity."""
import pandas as pd
from stellarbot_app.market_labels import pair_key, pair_label, pair_labels, pair_tooltip
from stellarbot_app.market_watchlist import terminal_pairs
from PySide6 import QtCore, QtWidgets
from PySide6.QtWidgets import QFrame,QVBoxLayout,QHBoxLayout
from src.modules.frames.bar_chart import BarChart
from src.modules.frames.orderbook_frame import OrderBookFrame
from src.modules.frames.candles_stick_chart import DexTradingChart
from src.modules.frames.heikin_ashi import HeikinAshi
from src.modules.frames.line_chart import LineChart
from src.modules.frames.renko import Renko
from src.modules.frames.workspace_ui import style_layout,header,label,secondary,status_message
from src.modules.frames.dex_terminal_panels import MarketRail, OrderTicket, RecentTrades


class Charts(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.chart_type="candle"
        self.available_charts={"bar":BarChart,"candle":DexTradingChart,"heikin-ashi":HeikinAshi,"line":LineChart,"renko":Renko}
        self._evidence={}
        self._pair_labels={}
        self._custom_pairs=[]
        outer=style_layout(self)
        outer.setContentsMargins(0,0,0,0)
        self.scroll=QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.content=QtWidgets.QWidget()
        self.scroll.setWidget(self.content)
        self.content.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self._fit_pending=False
        outer.addWidget(self.scroll,1)
        layout=style_layout(self.content)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
        self.content.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Ignored)
        layout.setContentsMargins(8,8,8,8)
        layout.setSpacing(7)
        self.setStyleSheet("""
            QFrame#dexPanel { background:#142337; border:1px solid #31465D; border-radius:8px; }
            QPushButton[side="buy"] { background:#116F59; color:#F3FFFA; }
            QPushButton[side="sell"] { background:#9D4052; color:#FFF4F6; }
            QPushButton[side]:disabled { background:#23374C; color:#8DA4B9; }
            QPushButton#dexBuySide { background:#173C38; color:#C9F8E7; border:1px solid #377E70; }
            QPushButton#dexBuySide:checked { background:#147961; color:#FFFFFF; border:2px solid #80EBD8; }
            QPushButton#dexSellSide { background:#472D3A; color:#FBE0E4; border:1px solid #956171; }
            QPushButton#dexSellSide:checked { background:#A74458; color:#FFFFFF; border:2px solid #F6A9B6; }
        """)
        title=QHBoxLayout()
        identity=QVBoxLayout()
        identity.setSpacing(1)
        identity.addWidget(label("Stellar DEX", "workspaceHeading"))
        identity.addWidget(label("Native order book · spot trading workstation"))
        title.addLayout(identity,1)
        account=controller.account_id
        self.session_label=label(f"{controller.network.upper()} · SPOT", "workspaceChip")
        self.session_label.setToolTip(account)
        title.addWidget(self.session_label)
        layout.addLayout(title)
        toolbar=QHBoxLayout()
        self.assets_combobox1=QtWidgets.QComboBox()
        self.assets_combobox2=QtWidgets.QComboBox()
        self.assets_combobox1.setMinimumContentsLength(6)
        self.assets_combobox1.setAccessibleName("Base asset")
        self.assets_combobox2.setAccessibleName("Quote asset")
        self.assets_combobox2.setMinimumContentsLength(8)
        self.chart_type_combobox=QtWidgets.QComboBox()
        self.chart_type_combobox.addItems(["candle","line","bar","renko","heikin-ashi"])
        self.chart_type_combobox.currentTextChanged.connect(self.update_chart_type)
        toolbar.addWidget(self.assets_combobox1)
        toolbar.addWidget(self.assets_combobox2,1)
        toolbar.addWidget(self.chart_type_combobox)
        toolbar.addWidget(secondary("Add chart",self.add_chart))
        toolbar.addWidget(secondary("Remove",self.remove_chart))
        toolbar.addWidget(secondary("Sync",self.sync_all_charts))
        toolbar.addWidget(secondary("Reverse pair",self._reverse))
        layout.addLayout(toolbar)
        controls=QHBoxLayout()
        self.markets_toggle=secondary("Hide markets",lambda:self._toggle_panel(self.markets,self.markets_toggle,"markets"))
        controls.addWidget(self.markets_toggle)
        controls.addWidget(secondary("Watchlist && alerts…",self._watchlist))
        controls.addWidget(secondary("Technical analysis…",self._analysis))
        controls.addStretch()
        layout.addLayout(controls)
        self.notebook=QtWidgets.QTabWidget()
        self.notebook.setTabsClosable(True)
        self.notebook.tabCloseRequested.connect(self.remove_chart_index)
        stats=QHBoxLayout()
        self.market_metric=label("Market —","workspaceChip")
        self.close_metric=label("Last completed close —","workspaceChip")
        self.change_metric=label("Window change —","workspaceChip")
        for metric in (self.market_metric,self.close_metric,self.change_metric):
            stats.addWidget(metric,1)
        layout.addLayout(stats)
        self.markets=MarketRail(self,controller,self.open_market)
        self.depth=OrderBookFrame(self,controller,embedded=True)
        self.depth.setMinimumWidth(200)
        self.ticket=OrderTicket(self,controller,self.bot)
        self.depth.price_selected.connect(self.ticket.use_price)
        self.splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        for panel in (self.markets,self.notebook,self.depth,self.ticket):
            self.splitter.addWidget(panel)
        for index in range(4):
            self.splitter.setCollapsible(index,False)
        self.splitter.setStretchFactor(1,4)
        self.splitter.setSizes([165,605,250,260])
        self.depth_toggle=secondary("Hide depth",self._toggle_depth)
        controls.addWidget(self.depth_toggle)
        self.ticket_toggle=secondary("Hide ticket",lambda:self._toggle_panel(self.ticket,self.ticket_toggle,"ticket"))
        controls.addWidget(self.ticket_toggle)
        self.recent=RecentTrades(self,controller)
        self.activity=QtWidgets.QTabWidget()
        self.activity.addTab(self.recent,"Recent market trades")
        self._activity_pages={}
        from src.modules.frames.offers import Offers
        from src.modules.frames.order_history import OrdersHistory
        from src.modules.frames.assets_frame import AssetsFrame
        for title, cls in (("My open offers",Offers),("My trade history",OrdersHistory),("Wallet assets",AssetsFrame)):
            if hasattr(self.bot,"records"):
                index=self.activity.addTab(QtWidgets.QWidget(),title)
                self._activity_pages[index]=cls
        self.activity.currentChanged.connect(self._activity_changed)
        self.dock=QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.dock.addWidget(self.splitter)
        self.dock.addWidget(self.activity)
        self.dock.setCollapsible(0,False)
        self.dock.setCollapsible(1,False)
        self.dock.setStretchFactor(0,3)
        self.dock.setStretchFactor(1,1)
        self.dock.setSizes([640,240])
        self.activity.setMinimumHeight(155)
        self.dock_toggle=secondary("Hide activity",lambda:self._toggle_panel(self.activity,self.dock_toggle,"activity"))
        controls.addWidget(self.dock_toggle)
        layout.addWidget(self.dock,1)
        self.notebook.currentChanged.connect(self._active_market)
        self.status_label=label("Select an issuer-qualified market","workspaceStatus")
        layout.addWidget(self.status_label)
        self.load_assets_from_smartbot()
        self.assets_combobox1.currentIndexChanged.connect(self._load_quotes)
        self.add_chart()
        self._active_market()
        self._compact=False
        self._schedule_fit()

    def eventFilter(self,watched,event):
        if hasattr(self,"_fit_pending") and ((watched is self.content and event.type()==QtCore.QEvent.Type.LayoutRequest)
                or (watched is self.scroll.viewport() and event.type()==QtCore.QEvent.Type.Resize)):
            self._schedule_fit()
        return super().eventFilter(watched,event)

    def _schedule_fit(self):
        if not self._fit_pending:
            self._fit_pending=True
            QtCore.QTimer.singleShot(0,self._fit_content)

    def _fit_content(self):
        self._fit_pending=False
        self.ticket.protect_controls()
        self.ticket.layout().activate()
        self.content.layout().activate()
        size=(self.scroll.viewport().size().expandedTo(self.content.minimumSizeHint())
              .expandedTo(self.content.minimumSize()))
        if self.content.size()!=size:
            self.content.resize(size)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"_compact") and event.size().width()<1080 and not self._compact:
            self._compact=True
            for panel,button,name in ((self.markets,self.markets_toggle,"markets"),(self.depth,self.depth_toggle,"depth")):
                panel.hide()
                button.setText("Show "+name)

    def _toggle_panel(self,panel,button,name):
        show=panel.isHidden()
        panel.setVisible(show)
        button.setText(("Hide " if show else "Show ")+name)

    def _activity_changed(self,index):
        if index==0:
            self.recent.read()
        elif index in self._activity_pages:
            cls=self._activity_pages.pop(index)
            container=self.activity.widget(index)
            inner=QVBoxLayout(container)
            inner.setContentsMargins(0,0,0,0)
            frame=cls(container,self.controller)
            frame.layout_body.setContentsMargins(6,5,6,5)
            frame.layout_body.setSpacing(5)
            inner.addWidget(frame)

    def _analysis(self):
        from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
        dialog=MarketIntelligenceDialog(self,self.controller,self._pairs)
        tab=self.notebook.currentWidget()
        if tab is not None:
            from stellarbot_app.market_watchlist import pair_text
            base,quote=pair_text(tab.pair)
            dialog.base.setText(base)
            dialog.quote.setText(quote)
        dialog.exec()
        dialog.deleteLater()

    def _reverse(self):
        tab=self.notebook.currentWidget()
        if tab is not None:
            self.open_market(tuple(reversed(tab.pair)))

    def _watchlist(self):
        from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
        dialog=MarketWatchlistDialog(self,self.controller,self._pairs)
        if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted and dialog.chosen_market:
            self.open_market(dialog.chosen_market)
        self.markets.render()
        dialog.deleteLater()

    def open_market(self,pair):
        if self.controller.bot is not self.bot:
            return
        if pair_key(pair) not in self._pair_labels:
            self._custom_pairs.append(pair)
            self.load_assets_from_smartbot()
        base,quote=pair
        for i in range(self.assets_combobox1.count()):
            if self.assets_combobox1.itemData(i)==base:
                self.assets_combobox1.setCurrentIndex(i)
                break
        for i in range(self.assets_combobox2.count()):
            if self.assets_combobox2.itemData(i)==quote:
                self.assets_combobox2.setCurrentIndex(i)
                break
        self._add_chart(pair,"candle")

    def _toggle_depth(self):
        hidden=self.depth.isHidden()
        self.depth.setVisible(hidden)
        self.depth_toggle.setText("Hide depth" if hidden else "Show depth")
        if hidden:
            self.depth._fetch_orderbook()

    def _active_market(self,*_):
        tab=self.notebook.currentWidget()
        pair=tab.pair if tab is not None else None
        self.depth.set_market(pair)
        self.ticket.set_market(pair)
        self.markets.set_market(pair)
        self.recent.set_market(pair)
        self.market_metric.setText(self._pair_labels.get(pair_key(pair),pair_label(pair)) if pair else "Market —")
        self.market_metric.setToolTip(pair_tooltip(pair) if pair else "")
        self._update_metrics()

    def _update_metrics(self):
        tab=self.notebook.currentWidget()
        evidence=self._evidence.get(tab.pair_key) if tab is not None else None
        self.close_metric.setText("Last completed close —")
        self.change_metric.setText("Window change —")
        if evidence is not None and not evidence.empty:
            first=float(evidence["Open"].iloc[0])
            last=float(evidence["Close"].iloc[-1])
            if first>0:
                self.close_metric.setText(f"Last completed close {last:.8g}")
                self.change_metric.setText(f"{len(evidence)} candles · {(last/first-1)*100:+.2f}%")

    def load_assets_from_smartbot(self):
        self.assets_combobox1.blockSignals(True)
        self.assets_combobox1.clear()
        self._pairs=terminal_pairs(tuple(self.bot._create_trading_pairs())+tuple(self._custom_pairs))
        self._pair_labels=pair_labels(self._pairs)
        self.markets.set_catalog(self._pairs)
        bases={}
        for base,_ in self._pairs:
            bases.setdefault(base.code,[])
            if base not in bases[base.code]:
                bases[base.code].append(base)
        for code,assets in bases.items():
            for index,base in enumerate(assets,1):
                text=code if len(assets)==1 else f"{code} · {index}"
                self.assets_combobox1.addItem(text,base)
                self.assets_combobox1.setItemData(self.assets_combobox1.count()-1,base.issuer or "native XLM",QtCore.Qt.ItemDataRole.ToolTipRole)
        self.assets_combobox1.blockSignals(False)
        self._load_quotes()

    def _load_quotes(self,*_):
        self.assets_combobox2.clear()
        selected=self.assets_combobox1.currentData()
        for pair in self._pairs:
            base,quote=pair
            if base!=selected:
                continue
            display=self._pair_labels[pair_key(pair)].split('/',1)[1]
            self.assets_combobox2.addItem(display,quote)
            self.assets_combobox2.setItemData(self.assets_combobox2.count()-1,pair_tooltip(pair),QtCore.Qt.ItemDataRole.ToolTipRole)

    @staticmethod
    def key(pair):
        return pair_key(pair)

    def add_chart(self):
        base,quote=self.assets_combobox1.currentData(),self.assets_combobox2.currentData()
        if base is None or quote is None:
            status_message(self.status_label,"No exact market selected.","idle")
            return
        self._add_chart((base,quote),self.chart_type)

    def _add_chart(self,pair,kind):
        key=self.key(pair)
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.pair_key==key and tab.kind==kind:
                self.notebook.setCurrentIndex(i)
                return
        if kind=="candle" and sum(self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count()))>=4:
            status_message(self.status_label,"Close a source chart before adding a fifth market.","unavailable")
            return
        if self.notebook.count()>=8:
            status_message(self.status_label,"Close a chart before adding another (maximum 8).","unavailable")
            return
        # A single candle source per pair feeds all derived chart types.
        if kind!="candle" and not any(self.notebook.widget(i).pair_key==key and self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count())):
            self._add_chart(pair,"candle")
            if not any(self.notebook.widget(i).pair_key==key and self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count())) or self.notebook.count()>=8:
                return
        tab=QtWidgets.QWidget()
        body=QVBoxLayout(tab)
        body.setContentsMargins(0,0,0,0)
        tab.pair_key,tab.kind,tab.pair=key,kind,pair
        cls=self.available_charts[kind]
        if kind=="candle":
            view=cls(tab,self.controller,pair=pair,embedded_ticket=True)
            view.data_ready.connect(lambda frame,k=key:self._update_evidence(k,frame))
        else:
            evidence=self._evidence.get(key,pd.DataFrame(columns=["Date","Open","High","Low","Close","Volume"]))
            view=cls(tab,self.controller,evidence.copy())
        tab.chart_widget=view
        body.addWidget(view)
        market=self._pair_labels.get(key,pair_label(pair))
        view.canvas.market=market
        view.canvas.setToolTip(pair_tooltip(pair))
        self.notebook.addTab(tab,f"{market} · {kind}")
        self.notebook.setTabToolTip(self.notebook.indexOf(tab),pair_tooltip(pair))
        self.notebook.setCurrentWidget(tab)
        status_message(self.status_label,"Exact-pair chart selected · awaiting or displaying completed candle evidence.","idle")

    def _update_evidence(self,key,frame):
        evidence=frame.reset_index().rename(columns={"open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
        if evidence.empty:
            evidence=pd.DataFrame(columns=["Date","Open","High","Low","Close","Volume"])
        self._evidence[key]=evidence
        self._update_metrics()
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.pair_key==key and tab.kind!="candle":
                tab.chart_widget.df=evidence.copy()
                tab.chart_widget.refresh_chart()

    def update_chart_type(self,kind=None):
        self.chart_type=kind or self.chart_type_combobox.currentText()

    def remove_chart(self):
        self.remove_chart_index(self.notebook.currentIndex())

    def remove_chart_index(self,i):
        if i<0:return
        tab=self.notebook.widget(i)
        if tab.kind=="candle":
            dependents=[j for j in range(self.notebook.count()) if j!=i and self.notebook.widget(j).pair_key==tab.pair_key]
            if dependents:
                status_message(self.status_label,"Close derived charts before their source candle chart.","unavailable")
                return
        self.notebook.removeTab(i)
        tab.deleteLater()

    def sync_all_charts(self):
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.kind=="candle":
                tab.chart_widget._refresh_data()
        status_message(self.status_label,"Refreshing source candle observations…","loading")

