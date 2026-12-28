"""Branded offline research workspace. A report is never a live order."""
import json
import os
from tempfile import NamedTemporaryFile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from threading import Event

from PySide6.QtCore import (
    QDateTime, QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, QTimeZone, QTimer,
    Signal, Slot,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDateTimeEdit, QFileDialog, QFormLayout, QFrame, QGridLayout, QHeaderView,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
    QScrollArea, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from stellarbot_app.brand import DESKTOP_STYLE, brand_icon
from stellarbot_app.research import (
    ResearchConfig, ResearchError, read_dataset, run_research,
)

DISPLAY_FILLS = 500


def _utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _asset_text(asset):
    return asset["code"]


def _percent(fraction):
    return f"{Decimal(fraction) * 100:.4f}%"


def _card(title, subtitle):
    frame = QFrame(objectName="card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 10, 14, 10)
    layout.addWidget(QLabel(title, objectName="sectionTitle"))
    label = QLabel(subtitle, objectName="muted")
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    layout.addWidget(label)
    return frame, layout


def _sample(points, limit=1000):
    """Preserve extrema of time buckets and endpoints for a bounded plot preview."""
    if len(points) <= limit:
        return points
    stride = (len(points) + limit // 2 - 1) // (limit // 2)
    selected = {0, len(points) - 1}
    for start in range(0, len(points), stride):
        indices = range(start, min(start + stride, len(points)))
        selected.add(min(indices, key=lambda i: points[i][1]))
        selected.add(max(indices, key=lambda i: points[i][1]))
    return [points[i] for i in sorted(selected)]


class EvidencePlot(QWidget):
    """Display-only rendering. Financial calculations stay in the Decimal engine."""
    def __init__(self, title, color):
        super().__init__()
        self.title, self.color = title, QColor(color)
        self.points = []
        self.setMinimumHeight(175)
        self.setAccessibleName(title)

    def set_series(self, points):
        self.points = _sample(points)
        self.setAccessibleDescription(
            f"{self.title}: {len(points)} completed observations" if points else "No result"
        )
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101D2D"))
        painter.setPen(QColor("#B7C8DA"))
        painter.drawText(12, 20, self.title)
        if not self.points:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Run research to display evidence")
            return
        x0, x1 = self.points[0][0], self.points[-1][0]
        y0 = min(y for _, y in self.points)
        y1 = max(y for _, y in self.points)
        span = y1 - y0
        box = QRectF(82, 38, max(1, self.width() - 96), max(1, self.height() - 74))
        for i in range(5):
            y = box.top() + i * box.height() / 4
            painter.setPen(QPen(QColor("#31465D"), 1))
            painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            if span or i == 2:
                painter.setPen(QColor("#B7C8DA"))
                label = f"{y1 - span * Decimal(i) / 4:.6g}"
                painter.drawText(QRectF(4, y - 10, 74, 20),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
        path = QPainterPath()
        for i, (stamp, value) in enumerate(self.points):
            x = box.left() + box.width() * (stamp - x0) / max(1, x1 - x0)
            y = box.center().y() if not span else box.bottom() - box.height() * float((value - y0) / span)
            (path.moveTo if i == 0 else path.lineTo)(QPointF(x, y))
        painter.setPen(QPen(self.color, 2))
        painter.drawPath(path)
        painter.setPen(QColor("#B7C8DA"))
        start_label = datetime.fromtimestamp(x0, timezone.utc).strftime("%m-%d %H:%M UTC")
        end_label = datetime.fromtimestamp(x1, timezone.utc).strftime("%m-%d %H:%M UTC")
        painter.drawText(QRectF(box.left(), box.bottom() + 4, box.width() / 2, 23),
                         Qt.AlignmentFlag.AlignLeft, start_label)
        painter.drawText(QRectF(box.center().x(), box.bottom() + 4, box.width() / 2, 23),
                         Qt.AlignmentFlag.AlignRight, end_label)



class _ResearchResult(QObject):
    ready = Signal(int, object, str)


class _ResearchJob(QRunnable):
    def __init__(self, generation, path, cutoff, config, cancelled, evaluator):
        super().__init__()
        self.generation, self.path, self.cutoff, self.config = generation, path, cutoff, config
        self.cancelled, self.evaluator = cancelled, evaluator
        self.result = _ResearchResult()

    def run(self):
        try:
            data = read_dataset(self.path, cancelled=self.cancelled.is_set)
            report = self.evaluator(data, self.cutoff, self.config, cancelled=self.cancelled.is_set)
            self.result.ready.emit(self.generation, report, "")
        except ResearchError as exc:
            self.result.ready.emit(self.generation, None, str(exc))
        except Exception:
            self.result.ready.emit(self.generation, None, "Research failed; no result was recorded.")


class ResearchWorkspace(QMainWindow):
    def __init__(self, parent=None, evaluator=run_research):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("StellarBot | Paper research")
        self.setWindowIcon(brand_icon())
        self.setStyleSheet(DESKTOP_STYLE)
        self.resize(1050, 820)
        self.setMinimumSize(460, 400)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._evaluator = evaluator
        self._generation = 0
        self._active_generation = None
        self._cancelled = None
        self._busy = False
        self.report = None

        scroll = QScrollArea()
        self._scroll = scroll
        scroll.setWidgetResizable(True)
        canvas = QWidget(objectName="canvas")
        layout = QVBoxLayout(canvas)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(QLabel("Paper Research", objectName="title"))
        banner = QLabel("OFFLINE · HYPOTHETICAL FILLS · NO WALLET AUTHORITY", objectName="eyebrow")
        banner.setWordWrap(True)
        layout.addWidget(banner)
        controls, form_layout = _card(
            "Experiment setup", "Load a local issuer-qualified candle JSON file. Results are not real orders."
        )
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.dataset_path = QLineEdit()
        self.dataset_path.setPlaceholderText("Select candle dataset (.json)")
        self.dataset_path.setAccessibleName("Local candle dataset path")
        self.browse = QPushButton("Browse")
        self.download_dataset = QPushButton("Download dataset")
        self.download_dataset.clicked.connect(self._download_dataset)
        pick = QHBoxLayout()
        pick.addWidget(self.dataset_path, 1)
        pick.addWidget(self.browse)
        pick.addWidget(self.download_dataset)
        form.addRow("Dataset", pick)
        self.cutoff = QDateTimeEdit(QDateTime.currentDateTimeUtc())
        self.cutoff.setTimeZone(QTimeZone.utc())
        self.cutoff.setDisplayFormat("yyyy-MM-dd HH:mm:ss 'UTC'")
        self.cutoff.setCalendarPopup(True)
        self.cutoff.setAccessibleName("Evaluation cutoff UTC")
        form.addRow("As-of UTC", self.cutoff)
        self.fields = {}
        labels = {
            "initial_cash": "Initial quote cash", "fee_bps": "Fee (bps)",
            "slippage_bps": "Slippage (bps)", "max_exposure": "Max exposure (fraction)",
            "drawdown_limit": "Drawdown limit (fraction)", "volume_participation": "Prior volume cap (fraction)",
        }
        for key, value in ResearchConfig().__dict__.items():
            field = QLineEdit(value)
            field.setMaxLength(32)
            field.setAccessibleName(labels[key])
            self.fields[key] = field
            label = QLabel(labels[key])
            label.setBuddy(field)
            form.addRow(label, field)
        form_layout.addLayout(form)
        actions = QHBoxLayout()
        self.run_button = QPushButton("Run paper research")
        self.cancel_button = QPushButton("Cancel")
        self.export_button = QPushButton("Export JSON report")
        self.cancel_button.setEnabled(False)
        self.export_button.setEnabled(False)
        for button in (self.run_button, self.cancel_button, self.export_button):
            actions.addWidget(button)
        form_layout.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName("Research in progress")
        self.progress.hide()
        form_layout.addWidget(self.progress)
        self.status = QLabel("No experiment run yet.", objectName="status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        form_layout.addWidget(self.status)
        layout.addWidget(controls)

        overview, summary = _card("Experiment results", "All values are modeled in quote asset units, not dollars.")
        self._overview = overview
        self.result_banner = QLabel("No result", objectName="eyebrow")
        self.result_banner.setWordWrap(True)
        summary.addWidget(self.result_banner)
        grid = QGridLayout()
        self.metrics = {}
        for i, (key, label) in enumerate((
            ("equity", "Ending equity (quote)"), ("return", "Return"),
            ("drawdown", "Maximum drawdown"), ("fees", "Modeled fees (quote)"),
            ("fills", "Simulated fills"), ("position", "Remaining base position"),
        )):
            heading = QLabel(label, objectName="muted")
            metric = QLabel("—", objectName="metric")
            metric.setAccessibleName(label)
            metric.setWordWrap(True)
            metric.setMinimumHeight(40)
            metric.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            heading.setMinimumHeight(22)
            grid.addWidget(heading, (i // 2) * 2, i % 2)
            grid.addWidget(metric, (i // 2) * 2 + 1, i % 2)
            self.metrics[key] = metric
        summary.addLayout(grid)
        self.evidence = QPlainTextEdit("No dataset evidence yet.")
        self.evidence.setReadOnly(True)
        self.evidence.setMinimumHeight(170)
        self.evidence.setMaximumHeight(220)
        self.evidence.setAccessibleName("Dataset and experiment evidence")
        summary.addWidget(self.evidence)
        layout.addWidget(overview)
        self.equity_plot = EvidencePlot("Equity in quote units", "#69E8D1")
        self.drawdown_plot = EvidencePlot("Drawdown (%)", "#FFA6B6")
        plots = QTabWidget()
        plots.addTab(self.equity_plot, "Equity")
        plots.addTab(self.drawdown_plot, "Drawdown")
        layout.addWidget(plots)

        fills_card, fills_layout = _card("Hypothetical trade history", "Preview at most 500 fills; export contains the full report.")
        self.fills = QTableWidget(0, 5)
        self.fills.setAccessibleName("Simulated fills")
        self.fills.setHorizontalHeaderLabels(["Side", "Fill time UTC", "Quantity", "Price", "Fee (quote)"])
        self.fills.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.fills.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.fills.setMinimumHeight(180)
        fills_layout.addWidget(self.fills)
        layout.addWidget(fills_card)
        scroll.setWidget(canvas)
        self.setCentralWidget(scroll)
        self.browse.clicked.connect(self._browse)
        self.run_button.clicked.connect(self._run)
        self.cancel_button.clicked.connect(self._cancel)
        self.export_button.clicked.connect(self._export)
        self.dataset_path.textChanged.connect(self._invalidate)
        self.cutoff.dateTimeChanged.connect(self._invalidate)
        for field in self.fields.values():
            field.textChanged.connect(self._invalidate)
        self._controls = [self.dataset_path, self.browse, self.download_dataset, self.cutoff, *self.fields.values()]

    def _message(self, message, error=False):
        self.status.setProperty("state", "error" if error else "normal")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(message)

    def _clear_report(self):
        self.report = None
        self.export_button.setEnabled(False)
        for metric in self.metrics.values():
            metric.setText("—")
        self.result_banner.setText("No result")
        self.evidence.setPlainText("No dataset evidence yet.")
        self.equity_plot.set_series([])
        self.drawdown_plot.set_series([])
        self.fills.setRowCount(0)

    def _invalidate(self):
        self._generation += 1
        self._clear_report()
        if not self._busy:
            self._message("Inputs changed. Run a new experiment.")

    def _download_dataset(self):
        from stellarbot_app.dataset_manager import DatasetManager
        dialog = DatasetManager(self)
        if dialog.exec() and dialog.saved_path:
            self.dataset_path.setText(dialog.saved_path)
            self.cutoff.setDateTime(QDateTime.fromSecsSinceEpoch(dialog.saved_end, QTimeZone.utc()))
        dialog.deleteLater()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select candle dataset", "", "JSON files (*.json)")
        if path:
            self.dataset_path.setText(path)

    def _set_busy(self, busy):
        self._busy = busy
        for control in self._controls:
            control.setEnabled(not busy)
        self.run_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        self.progress.setVisible(busy)

    @Slot()
    def _run(self):
        if self._busy:
            return
        self._invalidate()
        path = self.dataset_path.text().strip()
        if not path:
            self._message("Choose a local JSON dataset first.", True)
            return
        config = ResearchConfig(**{key: field.text().strip() for key, field in self.fields.items()})
        try:
            config.values()
        except ResearchError as exc:
            self._message(str(exc), True)
            return
        remember=getattr(self.parent(),"remember_research_config",None)
        if callable(remember):
            remember(config)
        self._cancelled = Event()
        self._active_generation = self._generation
        self._set_busy(True)
        self._message("Reading and evaluating completed candles…")
        job = _ResearchJob(self._generation, path, self.cutoff.dateTime().toSecsSinceEpoch(),
                           config, self._cancelled, self._evaluator)
        job.result.ready.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self._pool.start(job)

    @Slot()
    def _cancel(self):
        if self._busy and self._cancelled is not None:
            self._cancelled.set()
            self._generation += 1
            self._clear_report()
            self.cancel_button.setEnabled(False)
            self._message("Cancelling; partial results will be discarded.")

    @Slot(int, object, str)
    def _completed(self, generation, report, error):
        if generation != self._active_generation:
            return
        self._active_generation = None
        self._set_busy(False)
        self._cancelled = None
        if generation != self._generation:
            self._message("Research cancelled or superseded. No report was retained.")
            return
        if error or report is None:
            self._message(error or "Research did not produce a report.", True)
            return
        if (not isinstance(report, dict) or report.get("mode") != "offline_paper_research"
                or report.get("source_verification") != "user_supplied_unverified"
                or report.get("status") not in {"no_trades", "simulated_activity"}):
            self._message("Unexpected research evidence; no report retained.", True)
            return
        try:
            self._render_report(report)
        except (TypeError, ValueError, KeyError, ArithmeticError, OverflowError, OSError):
            self._clear_report()
            self._message("Invalid research evidence; no report retained.", True)
            return
        self.report = report
        self.export_button.setEnabled(True)
        QTimer.singleShot(0, self._show_results)

    def _show_results(self):
        if self.report is not None:
            self._scroll.verticalScrollBar().setValue(max(0, self._overview.y() - 20))

    def _render_report(self, report):
        if (not isinstance(report["equity_curve"], list)
                or len(report["equity_curve"]) != report["candle_count"]
                or not report["equity_curve"]
                or not isinstance(report["fills"], list)
                or len(report["fills"]) != report["simulated_fill_count"]
                or (report["status"] == "no_trades") != (not report["fills"])):
            raise ValueError("Inconsistent report counts")
        self.result_banner.setText("NO TRADES · HYPOTHETICAL" if report["status"] == "no_trades"
                                   else "SIMULATED ACTIVITY · NO LIVE EXECUTION")
        self.metrics["equity"].setText(report["ending_equity_quote"])
        self.metrics["return"].setText(_percent(report["return_fraction"]))
        self.metrics["drawdown"].setText(_percent(report["max_drawdown_fraction"]))
        self.metrics["fees"].setText(report["transaction_cost_quote"])
        self.metrics["fills"].setText(str(report["simulated_fill_count"]))
        self.metrics["position"].setText(report["ending_base_position"])
        self.evidence.setToolTip("\n".join(
            f"{side}: {report[key]['code']} · {report[key]['issuer'] or 'native'}"
            for side, key in (("Base", "base"), ("Quote", "quote"))
        ))
        self.evidence.setPlainText(
            f"Strategy: {report['strategy']} · {report['network']} · {report['interval_seconds']}s\n"
            f"Market: {_asset_text(report['base'])}/{_asset_text(report['quote'])}\n"
            f"Source: {report['source']} (user-supplied, unverified)\n"
            f"{report['candle_count']} completed candles · {_utc(report['first_open_time'])} → "
            f"{_utc(report['last_close_time'])}\nDataset SHA-256: {report['dataset_sha256']}\n"
            f"Configuration SHA-256: {report['configuration_sha256']}\n"
            f"Blocked signals/fills: {report['blocked_signal_or_fill_count']} · circuit breaker: "
            f"{'triggered' if report['circuit_breaker_triggered'] else 'not triggered'} · "
            f"final unfilled intent: {report['unfilled_final_intent'] or 'none'}"
        )
        points = report["equity_curve"]
        self.equity_plot.set_series([(r["at"], Decimal(r["equity_quote"])) for r in points])
        self.drawdown_plot.set_series([(r["at"], Decimal(r["drawdown"]) * 100) for r in points])
        preview = report["fills"][-DISPLAY_FILLS:]
        self.fills.setRowCount(len(preview))
        for i, fill in enumerate(preview):
            for col, value in enumerate((fill["side"], _utc(fill["filled_at"]), fill["quantity"],
                                         fill["price"], fill["quote_fee"])):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.fills.setItem(i, col, item)
        self._message("Completed: no trades (not break-even trading)." if report["status"] == "no_trades"
                      else "Completed: hypothetical fills only. No orders were submitted.")

    @Slot()
    def _export(self):
        if self.report is None or self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export research report", "stellarbot-research.json", "JSON files (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        staging = None
        try:
            # Complete the report beside the destination, then publish without
            # replacing an existing file. Failure leaves the destination untouched.
            target = Path(path)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                    prefix=".stellarbot-report-", delete=False) as file:
                staging = Path(file.name)
                json.dump(self.report, file, indent=2, sort_keys=True)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.link(staging, target)
        except FileExistsError:
            self._message("File already exists. Choose a new report filename.", True)
        except OSError:
            self._message("Could not safely save the report. Choose a writable local folder.", True)
        else:
            self._message("Hypothetical research report exported.")
        finally:
            if staging is not None:
                try:
                    staging.unlink(missing_ok=True)
                except OSError:
                    pass

    def closeEvent(self, event):
        if self._busy:
            self._cancel()
            if not self._pool.waitForDone(2000):
                self._message("Cancellation in progress. Close after the job stops.")
                event.ignore()
                return
            self._active_generation = None
            self._cancelled = None
            self._set_busy(False)
        super().closeEvent(event)
