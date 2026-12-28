"""Original DEX chart manager, preserving all five chart types and exact pair identity."""
import pandas as pd
from stellarbot_app.market_labels import pair_key, pair_label, pair_labels, pair_tooltip
from PySide6 import QtCore, QtWidgets
from PySide6.QtWidgets import QFrame,QVBoxLayout,QHBoxLayout
from src.modules.frames.bar_chart import BarChart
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
        layout=style_layout(self)
        header(layout,"DEX charts","Five chart types · synchronized, completed candles for exact Stellar assets.")
        toolbar=QHBoxLayout()
        self.assets_combobox1=QtWidgets.QComboBox()
        self.assets_combobox2=QtWidgets.QComboBox()
        self.chart_type_combobox=QtWidgets.QComboBox()
        self.chart_type_combobox.addItems(["candle","line","bar","renko","heikin-ashi"])
        self.chart_type_combobox.currentTextChanged.connect(self.update_chart_type)
        toolbar.addWidget(self.assets_combobox1)
        toolbar.addWidget(self.assets_combobox2,1)
        toolbar.addWidget(self.chart_type_combobox)
        toolbar.addWidget(secondary("Add chart",self.add_chart))
        toolbar.addWidget(secondary("Remove",self.remove_chart))
        toolbar.addWidget(secondary("Sync",self.sync_all_charts))
        layout.addLayout(toolbar)
        self.notebook=QtWidgets.QTabWidget()
        self.notebook.setTabsClosable(True)
        self.notebook.tabCloseRequested.connect(self.remove_chart_index)
        layout.addWidget(self.notebook,1)
        self.status_label=label("Select an issuer-qualified market","workspaceStatus")
        layout.addWidget(self.status_label)
        self.load_assets_from_smartbot()
        self.add_chart()

    def load_assets_from_smartbot(self):
        self.assets_combobox1.clear()
        self.assets_combobox2.clear()
        pairs=self.bot._create_trading_pairs()
        self._pair_labels=pair_labels(pairs)
        if pairs:
            self.assets_combobox1.addItem(pairs[0][0].code,pairs[0][0])
            for pair in pairs:
                base,quote=pair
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
        tab.pair_key,tab.kind=key,kind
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
