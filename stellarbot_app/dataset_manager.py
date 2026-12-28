"""Acquire a historical dataset and its coverage receipt from the desktop."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import Event

from PySide6.QtCore import QDateTime, QTimeZone, Qt
from PySide6.QtWidgets import (
    QComboBox, QDateTimeEdit, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QVBoxLayout,
)
from src.modules.frames.workspace_ui import LatestQuery
from stellarbot_app.research import ResearchError, parse_dataset
from stellarbot_app.market_data import (
    MarketDataError, _validate_window, acquire_history, asset_argument, write_new_bytes,
)

USDC_ISSUER = "GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN"


def save_bundle(path, result):
    """Publish only coverage-validated data; never overwrite either artifact."""
    path = Path(path)
    receipt_path = path.with_name(path.stem + ".coverage.json")
    if path.suffix.lower() != ".json" or path.exists() or receipt_path.exists():
        raise MarketDataError("Choose a new JSON filename; dataset and receipt must not exist.")
    if (result.dataset is None or result.receipt.get("status") != "coverage_validated"
            or sha256(result.dataset).hexdigest() != result.receipt.get("dataset_sha256")):
        raise MarketDataError("No coverage-validated dataset to save.")
    receipt=result.receipt
    try:
        dataset=parse_dataset(result.dataset,receipt["end_exclusive"])
        if (dataset.network!=receipt["network"] or dataset.base!=tuple(receipt["base"][k] for k in ("code","issuer"))
                or dataset.quote!=tuple(receipt["quote"][k] for k in ("code","issuer"))
                or dataset.interval_seconds!=receipt["interval_seconds"]
                or len(dataset.candles)!=receipt["dataset_candle_count"]
                or dataset.candles[0].open_time!=receipt["start"]
                or dataset.candles[-1].open_time+dataset.interval_seconds!=receipt["end_exclusive"]
                or receipt["missing_count"]!=0):
            raise ValueError
    except (ResearchError,ValueError,KeyError,TypeError):
        raise MarketDataError("Dataset does not match the coverage receipt.") from None
    write_new_bytes(receipt_path, json.dumps(result.receipt, indent=2, sort_keys=True).encode("utf-8"))
    # If this fails, the receipt remains useful evidence; no existing file is removed.
    write_new_bytes(path, result.dataset)
    return path, receipt_path


class DatasetManager(QDialog):
    def __init__(self, parent=None, *, acquire=acquire_history):
        super().__init__(parent)
        self.setWindowTitle("Historical dataset manager")
        self.resize(700, 460)
        self.acquire = acquire
        self.saved_path = None
        self.saved_end = None
        self._cancel = None
        self.query = LatestQuery(self)
        self.query.ready.connect(self._complete)
        layout = QVBoxLayout(self)
        intro = QLabel("Download completed Stellar DEX OHLCV candles and a coverage receipt. Missing intervals block export.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.network = QComboBox()
        self.network.addItems(["mainnet", "testnet"])
        self.base = QLineEdit("XLM")
        self.quote = QLineEdit("USDC:"+USDC_ISSUER)
        self.base.setPlaceholderText("XLM or CODE:ISSUER")
        self.quote.setPlaceholderText("XLM or CODE:ISSUER")
        self.interval = QComboBox()
        for name, seconds in (("1 minute",60),("5 minutes",300),("15 minutes",900),
                              ("1 hour",3600),("4 hours",14400),("1 day",86400)):
            self.interval.addItem(name, seconds)
        self.interval.setCurrentIndex(3)
        end = int(datetime.now(timezone.utc).timestamp())//3600*3600
        self.start_date = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(end-48*3600, QTimeZone.utc()))
        self.end_date = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(end, QTimeZone.utc()))
        for widget in (self.start_date,self.end_date):
            widget.setTimeZone(QTimeZone.utc())
            widget.setDisplayFormat("yyyy-MM-dd HH:mm:ss 'UTC'")
            widget.setCalendarPopup(True)
        for name, widget in (("Network",self.network),("Base asset",self.base),("Quote asset",self.quote),
                             ("Timeframe",self.interval),("Start UTC",self.start_date),("End UTC (exclusive)",self.end_date)):
            form.addRow(name,widget)
        layout.addLayout(form)
        self.status = QLabel("Choose the exact asset identities and a historical UTC window.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.download = QPushButton("Download and save dataset")
        self.cancel = QPushButton("Cancel")
        self.download.clicked.connect(self._download)
        self.cancel.clicked.connect(self.reject)
        actions.addWidget(self.download)
        actions.addWidget(self.cancel)
        layout.addLayout(actions)
        self._fields = (self.network,self.base,self.quote,self.interval,self.start_date,self.end_date,self.download)

    def _download(self):
        if self._cancel is not None:
            return
        try:
            base, quote = asset_argument(self.base.text().strip()), asset_argument(self.quote.text().strip())
            if base == quote:
                raise MarketDataError("Base and quote must be different exact assets.")
            start, end = self.start_date.dateTime().toSecsSinceEpoch(), self.end_date.dateTime().toSecsSinceEpoch()
            interval = self.interval.currentData()
            _validate_window(start,end,interval)
        except (ValueError, MarketDataError) as exc:
            self.status.setText(str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self,"Save dataset","dataset.json","JSON (*.json)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")
        if target.exists() or target.with_name(target.stem+".coverage.json").exists():
            self.status.setText("Choose a new name; the dataset or receipt already exists.")
            return
        network = self.network.currentText()
        self._target, self._end = target, end
        self._cancel = Event()
        cancelled = self._cancel
        for widget in self._fields:
            widget.setEnabled(False)
        self.status.setText("Acquiring exact-pair observations and checking coverage…")
        self.query.submit(lambda: self.acquire(network,base,quote,interval,start,end,cancelled=cancelled.is_set))

    def _complete(self, result, error):
        cancelled = self._cancel
        self._cancel = None
        for widget in self._fields:
            widget.setEnabled(True)
        if cancelled is None or cancelled.is_set():
            return
        if error or result is None:
            self.status.setText("Acquisition unavailable. No dataset saved.")
            return
        if result.dataset is None:
            self.status.setText(str(result.receipt.get("reason","Coverage unavailable"))+" · No dataset saved.")
            return
        try:
            path, _ = save_bundle(self._target,result)
        except MarketDataError as exc:
            self.status.setText(str(exc)+" Check whether a coverage receipt was saved.")
            return
        self.saved_path, self.saved_end = str(path), self._end
        self.accept()

    def reject(self):
        if self._cancel is not None:
            self._cancel.set()
        super().reject()
