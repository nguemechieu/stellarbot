"""Shared presentation primitives for StellarBot's original desktop frames."""
from __future__ import annotations
from copy import deepcopy
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QRunnable, QThreadPool
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QDialog, QFrame, QHeaderView, QHBoxLayout,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget
)

WORKSPACE_STYLE = """
QWidget#workspaceBackdrop, QFrame#workspaceBackdrop { background: #0D1725; }
QFrame#workspaceHeader, QFrame#workspaceNav { background: #142337; border: 1px solid #283D54; border-radius: 10px; }
QLabel#workspaceHeading { font-size: 27px; font-weight: 700; color:#F5FBFF; }
QLabel#workspaceSubtitle { color:#B7C8DA; font-size:13px; }
QLabel#workspaceChip { color:#80EBD8; background:#153A3C; padding:7px 12px; border:1px solid #3B7470; border-radius:8px; font-weight:600; }
QLabel#workspaceGroup { color:#9DB2C8; font-size:11px; font-weight:700; padding:6px; }
QListWidget#workspaceNavigation { background:transparent; border:0; outline:none; padding:3px; }
QListWidget#workspaceNavigation::item { padding:5px 9px; border-radius:6px; min-height:16px; color:#C8D8EA;}
QListWidget#workspaceNavigation::item:selected { background:#295D7D; color:#F5FBFF; }
QListWidget#workspaceNavigation::item:disabled { color:#829AB3; padding-top:6px; font-size:11px; }
QPushButton[secondary="true"] { background:#20364D; color:#ECF4FC; border:1px solid #47647E; }
QPushButton[secondary="true"]:hover { background:#2E4D69; }
QPushButton[secondary="true"]:disabled { color:#849BB3; background:#142337; border-color:#283D54; }
QGroupBox { background:#142337; border:1px solid #31465D; border-radius:9px; margin-top:18px; padding-top:12px; font-weight:600; }
QGroupBox::title { subcontrol-origin:margin; subcontrol-position:top left; padding:2px 9px; }
QMenuBar, QMenu, QStatusBar { background:#142337; color:#EAF2FA; }
QMenuBar::item:selected, QMenu::item:selected { background:#295D7D; }
QListWidget { background:#101D2D; border:1px solid #31465D; border-radius:7px; }
QTableWidget { gridline-color: #263E56; border-radius:9px; background:#101D2D; }
QHeaderView::section { color:#BFD1E3; background:#20334B; }
QLabel#workspaceStatus { background:#102C3A; color:#D6F7F1; border:1px solid #3F756F; padding:9px 12px; border-radius:8px; }
QLabel#workspaceStatus[state="unavailable"] { color:#FFD9E1; background:#392434; border-color:#AD6578; }
QLabel#workspaceStatus[state="loading"] { color:#CFE5FF; background:#20364D; border-color:#47647E; }
QLabel#workspaceStatus[state="idle"] { color:#B7C8DA; background:#20364D; border-color:#47647E; }
"""


def label(text, name="workspaceSubtitle"):
    widget = QLabel(str(text), objectName=name)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def secondary(text, callback=None):
    button = QPushButton(text)
    button.setProperty("secondary", True)
    if callback:
        button.clicked.connect(callback)
    return button


def header(layout, title, subtitle):
    row = QVBoxLayout()
    row.setSpacing(3)
    row.addWidget(label(title, "workspaceHeading"))
    row.addWidget(label(subtitle))
    layout.addLayout(row)


def style_layout(widget):
    widget.setObjectName("workspaceBackdrop")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(12)
    return layout


def status_message(widget, text, state="idle"):
    widget.setText(str(text))
    if widget.property("state") != state:
        widget.setProperty("state", state)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def value_text(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def asset_identity(value):
    if not isinstance(value, dict):
        return "—"
    kind = value.get("asset_type", "")
    if kind == "native":
        return "XLM"
    if kind == "liquidity_pool_shares":
        return "Pool shares:" + str(value.get("liquidity_pool_id", "—"))
    code, issuer = value.get("asset_code"), value.get("asset_issuer")
    return f"{code}:{issuer}" if code and issuer else "—"


class RecordPanel(QFrame):
    """Consistent sortable/filterable provider table, with identity-bound details."""
    def __init__(self, parent, controller, *, title, subtitle, resource, columns):
        super().__init__(parent)
        self.controller = controller
        self.bot = controller.bot
        self.resource, self.columns = resource, columns
        self._visible = ()
        self.layout_body = style_layout(self)
        header(self.layout_body, title, subtitle)
        tools = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter records…")
        self.filter.setAccessibleName(f"Filter {title}")
        self.filter.textChanged.connect(self.populate_table)
        tools.addWidget(self.filter, 1)
        self.refresh_button = secondary("Refresh", self.refresh)
        self.copy_button = secondary("Copy selected", self.copy_selected)
        self.detail_button = secondary("Details", self.show_details)
        self.copy_button.setEnabled(False)
        self.detail_button.setEnabled(False)
        tools.addWidget(self.refresh_button)
        tools.addWidget(self.copy_button)
        tools.addWidget(self.detail_button)
        self.layout_body.addLayout(tools)
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([c[0] for c in columns])
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch if len(columns)<=7 else QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultSectionSize(148)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._sort_column = 0
        self._sort_order = Qt.AscendingOrder
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.horizontalHeader().setSortIndicator(0,Qt.AscendingOrder)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_clicked)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.cellDoubleClicked.connect(lambda *_: self.show_details())
        self.layout_body.addWidget(self.table, 1)
        self.status_label = label("Awaiting provider observation", "workspaceStatus")
        self.layout_body.addWidget(self.status_label)
        self._last = None
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(1000)
        self.refresh_timer.timeout.connect(self.populate_table)
        self.refresh_timer.start()
        self.populate_table()

    def refresh(self):
        if not getattr(self.controller, "offline", False):
            self.bot.refresh_public_records()
        self.populate_table()

    def populate_table(self):
        if self.controller.bot is not self.bot:
            return
        observation = self.bot.records.get(self.resource)
        term = self.filter.text().casefold().strip()
        key = (observation, term, self._sort_column, self._sort_order, observation.description if observation.state=="ready" else "")
        if key == self._last:
            return
        self._last = key
        selected = self.selected_record()
        self.table.setSortingEnabled(False)
        self.table.clearContents()
        rows = []
        for raw in observation.rows:
            try:
                rendered = [value_text(c[1](raw)) for c in self.columns]
            except (ValueError, TypeError, KeyError, ArithmeticError):
                continue
            if term and term not in " ".join(rendered).casefold():
                continue
            rows.append((raw, rendered))
        def sort_key(row):
            value=row[1][self._sort_column]
            try:
                number=Decimal(value)
                if number.is_finite():
                    return (0,number)
            except (InvalidOperation,ValueError):
                pass
            return (1,value.casefold())
        rows.sort(key=sort_key,reverse=self._sort_order==Qt.DescendingOrder)
        self.table.setRowCount(len(rows))
        for index, (raw, rendered) in enumerate(rows):
            for col, value in enumerate(rendered):
                item = QTableWidgetItem(value)
                tooltip = self.columns[col][2](raw) if len(self.columns[col]) > 2 else value
                item.setToolTip(value_text(tooltip))
                if col == 0:
                    item.setData(Qt.UserRole, deepcopy(raw))
                self.table.setItem(index, col, item)
        if selected is not None:
            for index in range(self.table.rowCount()):
                if self.table.item(index, 0).data(Qt.UserRole) == selected:
                    self.table.selectRow(index)
                    break
        detail = observation.description
        if observation.state == "ready" and not observation.rows:
            detail = "Verified empty result · " + detail
        elif term:
            detail += f" · {len(rows)} matching"
        status_message(self.status_label, detail, observation.state)
        self._selection_changed()

    def _sort_clicked(self,column):
        order=Qt.DescendingOrder if self._sort_column==column and self._sort_order==Qt.AscendingOrder else Qt.AscendingOrder
        self.sort_by_column(column,order)

    def sort_by_column(self,column,order=Qt.AscendingOrder):
        if 0<=column<len(self.columns):
            self._sort_column,self._sort_order=column,order
            self.table.horizontalHeader().setSortIndicator(column,order)
            self.populate_table()

    def _selection_changed(self):
        available = self.selected_record() is not None
        self.copy_button.setEnabled(available)
        self.detail_button.setEnabled(available)

    def selected_record(self):
        if not hasattr(self, "table"):
            return None
        index = self.table.currentRow()
        if index < 0 or self.table.item(index, 0) is None:
            return None
        return self.table.item(index, 0).data(Qt.UserRole)

    def copy_selected(self):
        record = self.selected_record()
        if record is not None:
            QApplication.clipboard().setText(json.dumps(record, indent=2, ensure_ascii=False))

    def show_details(self):
        record = self.selected_record()
        if record is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Public record details")
        dialog.resize(660, 440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"{self.controller.network} · {self.resource}", "workspaceHeading"))
        field = QPlainTextEdit(json.dumps(record, indent=2, ensure_ascii=False))
        field.setReadOnly(True)
        layout.addWidget(field, 1)
        layout.addWidget(secondary("Close", dialog.close))
        dialog.exec()


class QuerySignals(QObject):
    done = Signal(int, object, str)


class QueryWorker(QRunnable):
    def __init__(self, generation, fn):
        super().__init__()
        self.generation, self.fn = generation, fn
        self.signals = QuerySignals()

    def run(self):
        try:
            result, error = self.fn(), ""
        except Exception:
            result, error = None, "Provider unavailable"
        try:
            self.signals.done.emit(self.generation, result, error)
        except RuntimeError:
            # Qt may retire the originating window while a bounded read finishes.
            # Nothing should be delivered to the deleted session.
            return


class LatestQuery(QObject):
    """Single outstanding query with latest-generation delivery and no UI-thread I/O."""
    ready = Signal(object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self._generation = 0
        self._worker = None
        self._pending = None

    @property
    def busy(self):
        return self._worker is not None

    def invalidate(self):
        """Discard queued work and suppress any result from the retired scope."""
        self._generation += 1
        self._pending = None

    def submit(self, fn):
        self._generation += 1
        self._pending = (self._generation, fn)
        if self._worker is None:
            self._start()

    def _start(self):
        if self._pending is None:
            return
        generation, fn = self._pending
        self._pending = None
        self._worker = QueryWorker(generation, fn)
        self._worker.signals.done.connect(self._complete)
        QThreadPool.globalInstance().start(self._worker)

    def _complete(self, generation, value, error):
        self._worker = None
        if generation == self._generation:
            self.ready.emit(value, error)
        self._start()

