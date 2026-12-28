"""Soroban development workspace; never accesses wallet signing sessions."""
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTemporaryDir
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from stellarbot_app.soroban_workspace import (
    ContractWorkspaceError, find_tool, local_command, local_environment,
)


class SorobanStudio(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("StellarBot · Soroban Studio")
        self.resize(790, 590)
        layout = QVBoxLayout(self)
        heading = QLabel("Soroban Studio · Local development")
        heading.setObjectName("workspaceHeading")
        layout.addWidget(heading)
        description = QLabel(
            "Testnet-first contract development. Initialize a Rust contract project, "
            "compile WebAssembly and run unit tests. No transactions are signed or sent."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QFormLayout()
        self.folder = QLineEdit()
        self.stellar = QLineEdit(find_tool("stellar"))
        self.cargo = QLineEdit(find_tool("cargo"))
        self.browse_buttons = []
        for title, field, directory in (
            ("Project folder", self.folder, True),
            ("Stellar CLI", self.stellar, False),
            ("Rust Cargo", self.cargo, False),
        ):
            row = QHBoxLayout()
            row.addWidget(field)
            button = QPushButton("Browse…")
            button.clicked.connect(
                lambda _checked=False, f=field, d=directory: self._browse(f, d)
            )
            row.addWidget(button)
            self.browse_buttons.append(button)
            form.addRow(title, row)
        layout.addLayout(form)
        self.trusted = QCheckBox(
            "I trust the selected tools and project source. Builds/tests can execute local code."
        )
        layout.addWidget(self.trusted)
        for field in (self.folder, self.stellar, self.cargo):
            field.textChanged.connect(lambda _text: self.trusted.setChecked(False))
        actions = QHBoxLayout()
        self.buttons = []
        for title, action in (("Create contract", "init"), ("Compile WASM", "build"),
                              ("Run unit tests", "test")):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, a=action: self._run(a))
            actions.addWidget(button)
            self.buttons.append(button)
        layout.addLayout(actions)
        self.status = QLabel("Choose a project and trusted local toolchain.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.document().setMaximumBlockCount(1500)
        layout.addWidget(self.output, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.config_dir = QTemporaryDir()
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)

    def _browse(self, field, directory):
        path = (QFileDialog.getExistingDirectory(self, "Select project folder") if directory
                else QFileDialog.getOpenFileName(self, "Select trusted executable")[0])
        if path:
            field.setText(path)
            self.trusted.setChecked(False)

    def _busy(self, busy):
        for field in (self.folder, self.stellar, self.cargo, self.trusted, *self.buttons, *self.browse_buttons):
            field.setEnabled(not busy)

    def _run(self, action):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        if not self.trusted.isChecked():
            self.status.setText("Confirm that the selected tools and source are trusted first.")
            return
        try:
            program, args, folder = local_command(
                action, self.folder.text(), self.stellar.text(), self.cargo.text()
            )
        except (ContractWorkspaceError, OSError) as exc:
            self.status.setText(str(exc))
            return
        if action in {"init", "build"} and args[:2] == ["contract", action]:
            if not self.config_dir.isValid():
                self.status.setText("Cannot create a temporary Stellar CLI configuration directory.")
                return
            # Stellar CLI 30 loads parent .env files unless explicitly disabled.
            # Never inherit unrelated project/provider credentials from ancestors.
            try:
                (Path(self.config_dir.path()) / "config.toml").write_text(
                    "[settings]\ndotenv_parent_resolution = false\n", encoding="utf-8"
                )
            except OSError:
                self.status.setText("Cannot initialize the isolated Stellar CLI configuration.")
                return
            args = ["--config-dir", self.config_dir.path(), *args]
        environment = QProcessEnvironment()
        for name, value in local_environment().items():
            environment.insert(name, value)
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(folder)
        self.output.clear()
        self.status.setText(f"Running local {action}…")
        self._busy(True)
        self.process.start(program, args)

    def _read_output(self):
        self.output.appendPlainText(bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace"))

    def _finished(self, code, exit_status):
        self._read_output()
        success = code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        self.status.setText("Local command completed successfully." if success else
                            f"Local command failed (exit {code}). Review the output.")
        self._busy(False)

    def _process_error(self, _error):
        self.status.setText("Local tool failed to start or run. Verify the executable and toolchain.")
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self._busy(False)

    def reject(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Wait for the local command to finish before closing.")
            return
        super().reject()

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Wait for the local command to finish before closing.")
            event.ignore()
            return
        super().closeEvent(event)
