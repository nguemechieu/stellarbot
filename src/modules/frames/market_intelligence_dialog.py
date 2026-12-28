"""An analysis-only dialog within the original Analysis frame."""
from datetime import datetime, timezone
from decimal import Decimal
from threading import Event

from PySide6.QtWidgets import (
    QAbstractItemView,QComboBox,QDialog,QHBoxLayout,QHeaderView,QLineEdit,
    QTableWidget,QTableWidgetItem,QTabWidget,QVBoxLayout,QWidget,
)

from src.modules.frames.workspace_ui import LatestQuery,label,secondary,status_message
from stellarbot_app.market_intelligence import VERSION,acquire_technical,recent_trades
from stellarbot_app.market_labels import pair_key,pair_labels
from stellarbot_app.market_watchlist import exact_pair,pair_text
from stellarbot_app.research import ResearchError


def utc(ts):
    return datetime.fromtimestamp(ts,timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def display(value):
    if value is None:
        return "Unavailable"
    return format(value,".10g") if isinstance(value,Decimal) else str(value)


def table(headers):
    widget = QTableWidget(0,len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().hide()
    return widget


def fill(widget,rows):
    widget.setRowCount(len(rows))
    for i,row in enumerate(rows):
        for j,value in enumerate(row):
            item=QTableWidgetItem(display(value))
            item.setToolTip(item.text())
            widget.setItem(i,j,item)


class MarketIntelligenceDialog(QDialog):
    def __init__(self,parent,controller,catalog,*,technical_reader=acquire_technical,
                 trade_reader=recent_trades):
        super().__init__(parent)
        self.controller,self.bot=controller,controller.bot
        self.network,self.account=controller.network,controller.account_id
        self.technical_reader,self.trade_reader=technical_reader,trade_reader
        self.cancelled=Event()
        self.busy=False
        self.scope=None
        self.setWindowTitle("Technical analysis & recent trades")
        self.resize(1020,740)
        layout=QVBoxLayout(self)
        layout.addWidget(label("Market intelligence","workspaceHeading"))
        layout.addWidget(label(f"{self.network.upper()} · read-only Stellar Horizon · {VERSION}"))
        toolbar=QHBoxLayout()
        self.picker=QComboBox()
        names=pair_labels(catalog)
        self.picker.addItem("Choose an exact market",None)
        for pair in catalog:
            self.picker.addItem(names[pair_key(pair)],pair)
        self.picker.setAccessibleName("Market catalog")
        self.interval=QComboBox()
        for title,seconds in (("5 min",300),("15 min",900),("1 hour",3600),("4 hours",14400),("1 day",86400)):
            self.interval.addItem(title,seconds)
        self.interval.setCurrentIndex(2)
        self.interval.setAccessibleName("Candle timeframe")
        toolbar.addWidget(self.picker,1)
        toolbar.addWidget(self.interval)
        layout.addLayout(toolbar)
        exact=QHBoxLayout()
        self.base=QLineEdit()
        self.quote=QLineEdit()
        for field,title in ((self.base,"Base: XLM or CODE:PUBLIC_ISSUER"),(self.quote,"Quote: XLM or CODE:PUBLIC_ISSUER")):
            field.setPlaceholderText(title)
            field.setAccessibleName(title)
            field.setMaxLength(69)
            exact.addWidget(field,1)
        layout.addLayout(exact)
        self.picker.currentIndexChanged.connect(self._choose)
        self.base.textChanged.connect(self._clear)
        self.quote.textChanged.connect(self._clear)
        self.interval.currentIndexChanged.connect(self._clear)
        controls=QHBoxLayout()
        self.technical_button=secondary("Analyze completed candles",lambda:self._read("technical"))
        self.trade_button=secondary("Load recent trades",lambda:self._read("trades"))
        controls.addWidget(self.technical_button)
        controls.addWidget(self.trade_button)
        controls.addStretch()
        layout.addLayout(controls)
        self.tabs=QTabWidget()
        technical=QWidget()
        tech=QVBoxLayout(technical)
        self.tech_info=label("No verified candle observation")
        tech.addWidget(self.tech_info)
        self.indicators=table(["Indicator","Value"])
        tech.addWidget(self.indicators,2)
        self.pivots=table(["Confirmed swing","Price","Candle open","Confirmed at"])
        tech.addWidget(self.pivots,1)
        tech.addWidget(label("Confirmed swings require two subsequent completed candles. Swing levels are observations, not guaranteed support or resistance."))
        self.tabs.addTab(technical,"Technical & structure")
        trades=QWidget()
        trade=QVBoxLayout(trades)
        self.trade_info=label("No recent trade observation")
        trade.addWidget(self.trade_info)
        self.trades=table(["Ledger close","Base amount","Quote amount","Realized ratio (quote/base)","Provider side","Trade ID"])
        trade.addWidget(self.trades,1)
        trade.addWidget(label("At most 100 recent trade prints; side is the provider's seller designation, not verified aggressor direction, market-wide volume or current order book liquidity."))
        self.tabs.addTab(trades,"Recent trades & observed flow")
        layout.addWidget(self.tabs,1)
        self.status=label("Choose a market and refresh either analysis.","workspaceStatus")
        layout.addWidget(self.status)
        layout.addWidget(secondary("Close",self.reject))
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self.finished.connect(lambda *_:self.cancelled.set())
        self._buttons()

    def _current(self):
        return self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==(self.network,self.account)

    def _buttons(self):
        enabled=self._current() and not self.busy and not getattr(self.controller,"offline",False)
        self.technical_button.setEnabled(enabled)
        self.trade_button.setEnabled(enabled)
        for widget in (self.picker,self.interval,self.base,self.quote):
            widget.setEnabled(not self.busy)
        if getattr(self.controller,"offline",False):
            status_message(self.status,"Offline · public market reads disabled.","idle")

    def _choose(self,*_):
        pair=self.picker.currentData()
        if pair:
            base,quote=pair_text(pair)
            self.base.setText(base)
            self.quote.setText(quote)

    def _clear(self,*_):
        if not hasattr(self,"indicators"):
            return
        fill(self.indicators,[])
        fill(self.pivots,[])
        fill(self.trades,[])
        self.tech_info.setText("No verified candle observation")
        self.trade_info.setText("No recent trade observation")

    def _read(self,kind):
        if self.busy or not self._current() or getattr(self.controller,"offline",False):
            return
        try:
            base,quote=pair_text(exact_pair(self.base.text().strip(),self.quote.text().strip()))
        except ValueError as exc:
            status_message(self.status,str(exc),"unavailable")
            return
        self.busy=True
        self.scope=(kind,base,quote,self.interval.currentData())
        if kind=="technical":
            fill(self.indicators,[])
            fill(self.pivots,[])
            self.tech_info.setText("Awaiting verified candle observation")
            self.tabs.setCurrentIndex(0)
        else:
            fill(self.trades,[])
            self.trade_info.setText("Awaiting recent trade evidence")
            self.tabs.setCurrentIndex(1)
        self._buttons()
        status_message(self.status,"Reading public market evidence…","loading")
        network,interval=self.network,self.scope[-1]
        cancelled=self.cancelled.is_set
        reader=self.technical_reader if kind=="technical" else self.trade_reader
        def read():
            try:
                if kind=="technical":
                    return reader(network,base,quote,interval,cancelled=cancelled),""
                return reader(network,base,quote,cancelled=cancelled),""
            except ResearchError as exc:
                return None,str(exc)
        self.query.submit(read)

    def _complete(self,result,error):
        self.busy=False
        self._buttons()
        if self.cancelled.is_set():
            return
        if not self._current():
            self._clear()
            status_message(self.status,"Account or network changed; reopen analysis.","unavailable")
            return
        kind,base,quote,interval=self.scope
        report,message=result if result is not None and not error else (None,"Provider unavailable.")
        if report is None:
            status_message(self.status,message or "Observation unavailable.","unavailable")
            return
        identity=lambda a:a[0] if a[1] is None else ":".join(a)
        if (report.network,identity(report.base),identity(report.quote))!=(self.network,base,quote):
            status_message(self.status,"Market evidence scope mismatch.","unavailable")
            return
        if kind=="technical":
            if report.interval!=interval:
                status_message(self.status,"Candle resolution mismatch.","unavailable")
                return
            age=int(datetime.now(timezone.utc).timestamp())-report.close_at
            state="ready" if 0<=age<=interval+120 else "unavailable"
            if state!="ready":
                status_message(self.status,"Completed candle window is stale; refresh analysis.","unavailable")
                return
            fill(self.indicators,[("Last completed close",report.close),*report.indicators])
            fill(self.pivots,[(p.kind,p.price,utc(p.candle_open),utc(p.confirmed_at)) for p in report.pivots[-12:][::-1]])
            self.tech_info.setText(f"{report.structure} · closed {utc(report.close_at)} · SHA-256 {report.dataset_sha256}")
            self.tech_info.setToolTip(report.source)
        else:
            fill(self.trades,[(utc(p.closed_at),p.base_amount,p.quote_amount,p.observed_price,p.provider_side,p.trade_id) for p in report.trades])
            sample_range=(f"{utc(report.trades[-1].closed_at)} – {utc(report.trades[0].closed_at)}" if report.trades else "No trades returned")
            self.trade_info.setText(f"{len(report.trades)} trade prints · {sample_range}\n"
                f"Base-unit sample volume: base seller {display(report.base_seller_volume)} · counter seller {display(report.counter_seller_volume)} · unclassified {display(report.unclassified_volume)}\n"
                f"Horizon ledger {report.ledger} · observed {utc(report.observed_at)}")
            self.trade_info.setToolTip("Response SHA-256: "+report.response_sha256)
        status_message(self.status,"Historical observation complete · read-only; refresh for newer evidence.","ready")
