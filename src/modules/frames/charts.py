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
        layout=style_layout(self)
        header(layout,"DEX terminal","Market research, depth and wallet-authorized limit orders.")
        toolbar=QHBoxLayout()
        self.assets_combobox1=QtWidgets.QComboBox()
        self.assets_combobox2=QtWidgets.QComboBox()
        self.assets_combobox1.setMinimumContentsLength(6)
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
        toolbar.addWidget(secondary("Watchlist…",self._watchlist))
        layout.addLayout(toolbar)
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
        self.depth=OrderBookFrame(self,controller,embedded=True)
        self.splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.notebook)
        self.splitter.addWidget(self.depth)
        self.splitter.setStretchFactor(0,3)
        self.splitter.setStretchFactor(1,2)
        self.splitter.setCollapsible(0,False)
        self.depth_toggle=secondary("Hide depth",self._toggle_depth)
        toolbar.addWidget(self.depth_toggle)
        layout.addWidget(self.splitter,1)
        self.notebook.currentChanged.connect(self._active_market)
        self.status_label=label("Select an issuer-qualified market","workspaceStatus")
        layout.addWidget(self.status_label)
        self.load_assets_from_smartbot()
        self.assets_combobox1.currentIndexChanged.connect(self._load_quotes)
        self.add_chart()
        self._active_market()

    def _watchlist(self):
        from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
        dialog=MarketWatchlistDialog(self,self.controller,self._pairs)
        if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted and dialog.chosen_market:
            self.open_market(dialog.chosen_market)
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
            view=cls(tab,self.controller,pair=pair)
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
        status_message(self.status_label,"Charts share the same exact-pair candle observation.","ready")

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
