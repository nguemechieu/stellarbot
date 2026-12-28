"""Scoped watchlist: exact pairs, bounded asynchronous reads and chart handoff."""
from datetime import datetime, timezone
from decimal import Decimal
import json
from collections import deque
from threading import Event

from PySide6.QtCore import Qt,QSettings,QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,QCheckBox,QComboBox,QDialog,QHBoxLayout,QHeaderView,
    QLineEdit,QTableWidget,QTableWidgetItem,QVBoxLayout,
)
from src.modules.frames.workspace_ui import LatestQuery,label,secondary,status_message
from stellarbot_app.market_labels import pair_key,pair_labels,pair_tooltip
from stellarbot_app.market_watchlist import (
    MAX_WATCH,MAX_AGE_SECONDS,exact_pair,pair_text,scan_watchlist,
)
from stellarbot_app.wallet_operations import WalletOperationError
from stellarbot_app.market_alerts_streaming import (
    MAX_ALERTS, AlertMonitor, dump_rules, load_rules, make_rule, stream_market,
)
from stellarbot_app.market_watchlist import WatchReport, WatchRow


def display(value):
    if value is None:
        return "—"
    return format(value,".10g") if isinstance(value,Decimal) else str(value)


class MarketWatchlistDialog(QDialog):
    def __init__(self,parent,controller,catalog,*,reader=scan_watchlist,settings=None,streamer=stream_market):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.network,self.account=controller.network,controller.account_id
        self.reader=reader
        self.streamer=streamer
        self.stream_cancel=None
        self.stream_rows=deque(maxlen=100)
        self.settings=settings if settings is not None else QSettings("StellarBot","MarketWatchlist")
        self.storage=f"markets/{self.network}/{self.account}"
        self.alert_storage=f"alerts/{self.network}/{self.account}"
        self.alerts=AlertMonitor(self.network,load_rules(self.settings.value(self.alert_storage,None)))
        self.catalog=tuple(catalog)
        self.pairs=self._load()
        self.report=None
        self.chosen_market=None
        self.busy=False
        self.setWindowTitle("DEX market watchlist")
        self.resize(1050,790)
        layout=QVBoxLayout(self)
        layout.addWidget(label("Market watchlist","workspaceHeading"))
        layout.addWidget(label(f"{self.network.upper()} · exact Stellar assets · up to {MAX_WATCH} markets per scan"))
        add=QHBoxLayout()
        self.picker=QComboBox()
        names=pair_labels(self.catalog)
        for pair in self.catalog:
            self.picker.addItem(names[pair_key(pair)],pair)
            self.picker.setItemData(self.picker.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)
        add.addWidget(self.picker,1)
        self.add_button=secondary("Add selected market",self._add_selected)
        add.addWidget(self.add_button)
        layout.addLayout(add)
        custom=QHBoxLayout()
        self.base=QLineEdit()
        self.base.setPlaceholderText("Base: XLM or CODE:PUBLIC_ISSUER")
        self.quote=QLineEdit()
        self.quote.setPlaceholderText("Quote: XLM or CODE:PUBLIC_ISSUER")
        self.base.setMaxLength(69)
        self.quote.setMaxLength(69)
        custom.addWidget(self.base,1)
        custom.addWidget(self.quote,1)
        self.custom_button=secondary("Add exact market",self._add_custom)
        custom.addWidget(self.custom_button)
        layout.addLayout(custom)
        controls=QHBoxLayout()
        self.refresh=secondary("Refresh watchlist",self._refresh)
        self.remove=secondary("Remove selected",self._remove)
        self.open_chart=secondary("Open chart",self._open)
        self.auto=QCheckBox("Auto refresh (60s)")
        self.stream=secondary("Stream selected",self._toggle_stream)
        self.sort=QComboBox()
        self.sort.addItems(["Watchlist order","Tightest valid spread"])
        self.sort.currentIndexChanged.connect(self._render)
        for item in (self.refresh,self.remove,self.open_chart,self.auto,self.stream,self.sort):
            controls.addWidget(item)
        controls.addStretch()
        layout.addLayout(controls)
        self.table=QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(["Market","Best bid","Best ask","Midpoint","Spread (bps)","State","Observed UTC"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.table.cellDoubleClicked.connect(lambda *_:self._open())
        layout.addWidget(self.table,1)
        self.status=label("Refresh to observe public market levels.","workspaceStatus")
        layout.addWidget(self.status)
        alert_controls=QHBoxLayout()
        self.alert_metric=QComboBox()
        self.alert_metric.addItem("Midpoint price","midpoint")
        self.alert_metric.addItem("Spread (bps)","spread_bps")
        self.alert_condition=QComboBox()
        self.alert_condition.addItem("Crosses at or above","above")
        self.alert_condition.addItem("Crosses at or below","below")
        self.alert_threshold=QLineEdit()
        self.alert_threshold.setPlaceholderText("Threshold")
        self.alert_threshold.setAccessibleName("Alert threshold")
        self.alert_threshold.setMaxLength(35)
        self.alert_add=secondary("Add alert for selected market",self._add_alert)
        for item in (self.alert_metric,self.alert_condition,self.alert_threshold,self.alert_add):
            alert_controls.addWidget(item)
        layout.addLayout(alert_controls)
        rule_controls=QHBoxLayout()
        self.rule_picker=QComboBox()
        self.rule_remove=secondary("Remove alert",self._remove_alert)
        rule_controls.addWidget(self.rule_picker,1)
        rule_controls.addWidget(self.rule_remove)
        layout.addLayout(rule_controls)
        self.alert_status=label("Local alerts run only while this watchlist is open. First fresh reading establishes a baseline.","workspaceStatus")
        layout.addWidget(self.alert_status)
        self.alert_history=QComboBox()
        self.alert_history.setAccessibleName("Recent local alert events")
        self.alert_history.addItem("No alerts triggered in this session")
        layout.addWidget(self.alert_history)
        self._render_rules()
        layout.addWidget(label("Midpoint and spread are computed from observed top-of-book prices. No execution quote, market volume or investment ranking is implied."))
        layout.addWidget(secondary("Close",self.reject))
        self.query=LatestQuery(self)
        self.query.ready.connect(self._complete)
        self.stream_query=LatestQuery(self)
        self.stream_query.ready.connect(self._stream_complete)
        self.stream_timer=QTimer(self)
        self.stream_timer.timeout.connect(self._drain_stream)
        self.stream_timer.start(1000)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(5000)
        self._last_auto=None
        self._render()
        if getattr(controller,"offline",False):
            status_message(self.status,"Offline · edit watchlist or open chart; public scan disabled.","idle")

    def _current(self):
        return self.controller.bot is self.bot and (self.controller.network,self.controller.account_id)==(self.network,self.account)

    def _load(self):
        raw=self.settings.value(self.storage,None)
        if raw is None:
            return list(self.catalog[:4])
        try:
            if not isinstance(raw,str) or len(raw)>2000:
                raise ValueError
            rows=json.loads(raw)
            if not isinstance(rows,list) or len(rows)>MAX_WATCH:
                raise ValueError
            result=[]
            seen=set()
            for row in rows:
                if not isinstance(row,list) or len(row)!=2:
                    raise ValueError
                pair=exact_pair(*row)
                if pair_text(pair) not in seen:
                    seen.add(pair_text(pair))
                    result.append(pair)
            return result
        except (ValueError,TypeError,WalletOperationError):
            return []

    def _save(self):
        self.settings.setValue(self.storage,json.dumps([pair_text(pair) for pair in self.pairs]))
        self.settings.sync()
        if self.settings.status()!=QSettings.Status.NoError:
            status_message(self.status,"Watchlist edited for this session; preference could not be saved.","unavailable")

    def _selected(self):
        row=self.table.currentRow()
        item=self.table.item(row,0) if row>=0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _buttons(self):
        current=self._current()
        selected=self._selected() if hasattr(self,"table") else None
        offline=getattr(self.controller,"offline",False)
        streaming=self.stream_cancel is not None
        self.refresh.setEnabled(current and bool(self.pairs) and not self.busy and not offline and not streaming)
        self.stream.setEnabled(streaming or (current and selected is not None and not self.busy and not offline))
        self.alert_add.setEnabled(current and selected is not None and len(self.alerts.rules)<MAX_ALERTS)
        self.rule_remove.setEnabled(current and bool(self.alerts.rules))
        self.auto.setEnabled(current and not offline and not streaming)
        self.remove.setEnabled(current and selected is not None and not self.busy and not streaming)
        self.open_chart.setEnabled(current and selected is not None)
        self.add_button.setEnabled(current and not self.busy and not streaming and bool(self.catalog) and len(self.pairs)<MAX_WATCH)
        self.custom_button.setEnabled(current and not self.busy and not streaming and len(self.pairs)<MAX_WATCH)

    def _add(self,pair):
        if not self._current() or self.busy or self.stream_cancel is not None:
            return
        if pair is None or len(self.pairs)>=MAX_WATCH:
            status_message(self.status,"Select a market or remove one before adding another.","unavailable")
            return
        if any(pair_text(p)==pair_text(pair) for p in self.pairs):
            status_message(self.status,"This exact market is already on the watchlist.","idle")
            return
        self.pairs.append(pair)
        self.report=None
        status_message(self.status,"Watchlist updated. Refresh to observe the selected markets.")
        self._save()
        self._render()

    def _add_selected(self):
        self._add(self.picker.currentData())

    def _add_custom(self):
        try:
            pair=exact_pair(self.base.text().strip(),self.quote.text().strip())
        except WalletOperationError as exc:
            status_message(self.status,str(exc),"unavailable")
            return
        self._add(pair)

    def _remove(self):
        identity=self._selected()
        if self.busy or self.stream_cancel is not None or identity is None or not self._current():
            return
        self.pairs=[p for p in self.pairs if pair_text(p)!=tuple(identity)]
        self.report=None
        status_message(self.status,"Watchlist updated. Refresh to observe the selected markets.")
        self._save()
        self._render()

    def _open(self):
        identity=self._selected()
        if not identity or not self._current():
            return
        self.chosen_market=exact_pair(*identity)
        self.accept()

    def _render(self,*_):
        selected=self._selected()
        now=datetime.now(timezone.utc)
        observations={row.pair:row for row in self.report.rows} if self.report else {}
        names=pair_labels(tuple(self.catalog)+tuple(self.pairs))
        pairs=list(self.pairs) if self._current() else []
        def fresh(row):
            return row is not None and row.observed_at is not None and -5<=(now-row.observed_at).total_seconds()<=MAX_AGE_SECONDS and (now-self.report.ledger_closed_at).total_seconds()<=MAX_AGE_SECONDS
        if self.sort.currentIndex()==1:
            def sort_key(pair):
                row=observations.get(pair_text(pair))
                return (0,row.spread_bps) if fresh(row) and row.state=="READY" else (1,names[pair_key(pair)])
            pairs.sort(key=sort_key)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(pairs))
        for index,pair in enumerate(pairs):
            identity=pair_text(pair)
            row=observations.get(identity)
            valid=fresh(row)
            state=row.state if row else "REFRESHING" if self.busy else "NOT_SCANNED"
            if row and row.observed_at is not None and not valid:
                state="STALE"
            values=(names[pair_key(pair)],display(row.bid) if valid else "—",display(row.ask) if valid else "—",
                    display(row.midpoint) if valid else "—",display(row.spread_bps) if valid else "—",state,
                    row.observed_at.strftime("%H:%M:%S") if row and row.observed_at else "—")
            for col,value in enumerate(values):
                item=QTableWidgetItem(value)
                if col==0:
                    item.setData(Qt.ItemDataRole.UserRole,identity)
                    item.setToolTip(pair_tooltip(pair))
                elif col==5 and row:
                    item.setToolTip(row.note)
                self.table.setItem(index,col,item)
            if selected and tuple(selected)==identity:
                self.table.selectRow(index)
        self.table.blockSignals(False)
        self._buttons()

    def _refresh(self):
        if not self._current() or self.busy or self.stream_cancel is not None or not self.pairs or getattr(self.controller,"offline",False):
            return
        self.busy=True
        self.report=None
        self._last_auto=datetime.now(timezone.utc)
        network,pairs=self.network,tuple(self.pairs)
        status_message(self.status,"Reading Horizon network, ledger and selected order books…","loading")
        self._render()
        def read():
            try:
                return self.reader(network,pairs),""
            except WalletOperationError as exc:
                return None,str(exc)
        self.query.submit(read)

    def _complete(self,result,error):
        self.busy=False
        report,message=result if result is not None and not error else (None,"Provider unavailable.")
        if not self._current():
            self.report=None
            self.alerts.clear()
            status_message(self.status,"Account or network changed; observation discarded.","unavailable")
        elif (report is None or report.network!=self.network or tuple(row.pair for row in report.rows)!=tuple(pair_text(p) for p in self.pairs)):
            self.report=None
            self.alerts.clear()
            status_message(self.status,message or "Watchlist scope mismatch.","unavailable")
        else:
            self.report=report
            self._observe_alerts(report)
            ready=sum(row.state=="READY" for row in report.rows)
            state="ready" if ready else "unavailable" if all(row.state in ("UNAVAILABLE","NOT_SCANNED") for row in report.rows) else "idle"
            status_message(self.status,f"{ready}/{len(report.rows)} two-sided markets · scan-start ledger {report.ledger} · refresh observations periodically.",state)
        self._render()

    def _tick(self):
        if not self._current():
            self.report=None
            self.alerts.clear()
            if self.stream_cancel is not None:
                self.stream_cancel.set()
            status_message(self.status,"Account or network changed; reopen the watchlist.","unavailable")
        self._render()
        if self.auto.isChecked() and self.isVisible() and not self.busy and self.stream_cancel is None:
            if self._last_auto is None or (datetime.now(timezone.utc)-self._last_auto).total_seconds()>=60:
                self._refresh()


    def _render_rules(self):
        self.rule_picker.clear()
        names=pair_labels(tuple(self.catalog)+tuple(self.pairs))
        for rule in self.alerts.rules:
            pair=exact_pair(*rule.pair)
            name=names.get(pair_key(pair),pair_tooltip(pair))
            self.rule_picker.addItem(f"{name} · {rule.metric} {rule.condition} {rule.threshold}",rule)
            self.rule_picker.setItemData(self.rule_picker.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)

    def _save_alerts(self):
        self.settings.setValue(self.alert_storage,dump_rules(self.alerts.rules))
        self.settings.sync()
        if self.settings.status()!=QSettings.Status.NoError:
            status_message(self.alert_status,"Alert preference could not be saved; session only.","unavailable")
        self._render_rules()
        self._buttons()

    def _add_alert(self):
        identity=self._selected()
        if not self._current() or not identity or len(self.alerts.rules)>=MAX_ALERTS:
            return
        try:
            rule=make_rule(identity,self.alert_metric.currentData(),self.alert_condition.currentData(),self.alert_threshold.text().strip())
        except ValueError as exc:
            status_message(self.alert_status,str(exc),"unavailable")
            return
        if rule in self.alerts.rules:
            status_message(self.alert_status,"This exact alert already exists.")
            return
        self.alerts.rules.append(rule)
        status_message(self.alert_status,"Alert added. First fresh observation establishes a baseline.")
        self._save_alerts()

    def _remove_alert(self):
        rule=self.rule_picker.currentData()
        if not self._current() or rule not in self.alerts.rules:
            return
        self.alerts.rules.remove(rule)
        self.alerts.last.pop(rule,None)
        status_message(self.alert_status,"Alert removed.")
        self._save_alerts()

    def _observe_alerts(self,report):
        for rule,value,observed in self.alerts.observe(report):
            message=f"{' / '.join(rule.pair)} · {rule.metric} {rule.condition} {rule.threshold} · observed {display(value)} at {observed:%H:%M:%S} UTC"
            if self.alert_history.itemText(0)=="No alerts triggered in this session":
                self.alert_history.clear()
            self.alert_history.insertItem(0,message)
            self.alert_history.setCurrentIndex(0)
            if self.alert_history.count()>100:
                self.alert_history.removeItem(100)
            status_message(self.alert_status,"Local alert · "+message,"ready")

    def _toggle_stream(self):
        if self.stream_cancel is not None:
            self.stream_cancel.set()
            self.stream.setText("Stopping stream…")
            self.stream.setEnabled(False)
            return
        identity=self._selected()
        if self.busy or not identity or not self._current() or getattr(self.controller,"offline",False):
            return
        self.auto.setChecked(False)
        cancel=Event()
        self.stream_cancel=cancel
        self.stream_rows.clear()
        self.stream_identity=tuple(identity)
        self.report=None
        self.alerts.clear()
        self.stream.setText("Stop stream")
        status_message(self.status,"Checking Horizon identity and opening a bounded public order-book stream…","loading")
        network,pair,streamer,queue=self.network,exact_pair(*identity),self.streamer,self.stream_rows
        self._render()
        self.stream_query.submit(lambda:streamer(network,pair,queue.append,cancel))

    def _drain_stream(self):
        if self.stream_cancel is None or self.stream_cancel.is_set() or not self._current():
            self.stream_rows.clear()
            return
        while self.stream_rows:
            report=self.stream_rows.popleft()
            if (report.network!=self.network or len(report.rows)!=1 or
                report.rows[0].pair!=self.stream_identity):
                continue
            self._observe_alerts(report)
            rows=tuple(report.rows[0] if pair_text(p)==self.stream_identity else
                       WatchRow(pair_text(p),"NOT_SCANNED",note="Stream observes selected market only.")
                       for p in self.pairs)
            self.report=WatchReport(report.network,report.ledger,report.ledger_closed_at,rows)
        if self.report is not None:
            row=next((r for r in self.report.rows if r.pair==self.stream_identity),None)
            now=datetime.now(timezone.utc)
            fresh=(row is not None and row.observed_at is not None and
                   -5<=(now-row.observed_at).total_seconds()<=MAX_AGE_SECONDS and
                   -5<=(now-self.report.ledger_closed_at).total_seconds()<=MAX_AGE_SECONDS)
            if fresh:
                status_message(self.status,f"Selected order book · SSE observations received · verification ledger {self.report.ledger} · observed UTC is receipt time.","ready")
            else:
                status_message(self.status,"Stream observations stale; awaiting verified updates.","unavailable")
        self._render()

    def _stream_complete(self,result,error):
        if self.stream_cancel is None:
            return
        self._drain_stream()
        self.stream_cancel=None
        self.stream.setText("Stream selected")
        self.alerts.clear()
        message=result if not error and isinstance(result,str) else "Stream unavailable. Use Refresh or 60-second polling."
        if not self._current():
            self.report=None
            message="Account or network changed; reopen the watchlist."
        status_message(self.status,message,"idle")
        self._render()

    def done(self,result):
        if self.stream_cancel is not None:
            self.stream_cancel.set()
        self.timer.stop()
        self.stream_timer.stop()
        self.alerts.clear()
        super().done(result)
