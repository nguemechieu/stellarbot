from __future__ import annotations

from typing import Optional

from PySide6 import QtWidgets, QtCore
from PySide6.QtWidgets import (
    QGridLayout, QVBoxLayout, QDialog, QLabel,
    QPushButton, QFileDialog, QMessageBox, QCheckBox, QLineEdit
)
from stellar_sdk import Keypair, StrKey
from stellarbot_app.public_account import ObservationError, fetch_account, valid_account

from src.modules.engine.settings_manager import SettingsManager


# ---------------------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------------------
def is_valid_stellar_secret(secret_key: str) -> bool:
    """Validate the format of a Stellar secret key."""
    return StrKey.is_valid_ed25519_secret_seed(secret_key)


def is_valid_stellar_account_id(account_id: str) -> bool:
    """Validate the format of a Stellar account ID."""
    return valid_account(account_id)


# ---------------------------------------------------------------------
# Custom Exception
# ---------------------------------------------------------------------
class SQLAlchemyError(Exception):
    """A custom exception for SQLAlchemy errors."""
    pass


# ---------------------------------------------------------------------
# Login Frame
# ---------------------------------------------------------------------
class Login(QtWidgets.QFrame):
    """Modern Stellar Network Login Frame with async validation."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, controller=None):
        super().__init__(parent)

        self.controller = controller
        self._fetch = getattr(controller, "fetch_account", fetch_account)
        self._worker = None
        self.network = QtWidgets.QComboBox(self)
        self.network.addItems(["testnet", "mainnet"])
        self.settings = SettingsManager.load_settings()

        # --- Widgets
        self.account_id_entry = QLineEdit(self)
        self.secret_key_entry = QLineEdit(self)
        self.password_toggle_btn = QPushButton("Show", self)
        self.remember_me = QCheckBox("Remember Me", self)
        self.login_button = QPushButton("Login", self)
        self.create_account_button = QPushButton("Create New Account", self)
        self.network_status_label = QLabel("Select a network and sign in.", self)
        self.info_label = QLabel("", self)



        self._init_ui()
        self._restore_settings()


    # ------------------------------------------------------------------
    # UI Setup
    # ------------------------------------------------------------------
    def _init_ui(self) -> None:
        """Build and style the UI."""
        layout = QGridLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(10)
        layout.setAlignment(QtCore.Qt.AlignTop)

        title = QLabel("🔐 Stellar Network Login")
        title.setStyleSheet("font-size: 20px; font-weight: bold; color: #1976D2;")
        layout.addWidget(title, 0, 0, 1, 3)

        layout.addWidget(QLabel("Account ID:"), 1, 0)
        self.account_id_entry.setPlaceholderText("Enter your Stellar Account ID")
        layout.addWidget(self.account_id_entry, 1, 1, 1, 2)

        layout.addWidget(QLabel("Secret Key:"), 2, 0)
        self.secret_key_entry.setPlaceholderText("Optional local key verification; never saved")
        self.secret_key_entry.setEchoMode(QtWidgets.QLineEdit.Password)
        layout.addWidget(self.secret_key_entry, 2, 1)
        self.password_toggle_btn.clicked.connect(self._toggle_password_visibility)
        layout.addWidget(self.password_toggle_btn, 2, 2)

        layout.addWidget(QLabel("Network:"), 3, 0)
        layout.addWidget(self.network, 3, 1, 1, 2)
        layout.addWidget(self.remember_me, 4, 0)
        self.remember_me.setChecked(self.settings.get("remember_me", False))

        layout.addWidget(self.login_button, 5, 1)
        layout.addWidget(self.create_account_button, 5, 0)

        self.login_button.clicked.connect(self._login)
        self.create_account_button.clicked.connect(self._create_new_account)

        self.network_status_label.setStyleSheet("color: orange; font-size: 13px;")
        layout.addWidget(self.network_status_label, 6, 0, 1, 3)

        self.info_label.setStyleSheet("color: red; font-size: 13px;")
        layout.addWidget(self.info_label, 7, 0, 1, 3)
        note = QLabel("Public-account access does not grant signing authority. If provided, the key is verified locally and immediately discarded. Never reuse an exposed seed.")
        note.setWordWrap(True)
        layout.addWidget(note, 8, 0, 1, 3)



        self.setLayout(layout)


    # ------------------------------------------------------------------
    # Restore Saved Settings
    # ------------------------------------------------------------------
    def _restore_settings(self) -> None:
        if acc := self.settings.get("account_id"):
            self.account_id_entry.setText(acc)

    # ------------------------------------------------------------------
    # Login Logic
    # ------------------------------------------------------------------
    def _login(self) -> None:
        if self._worker is not None:
            return
        account = self.account_id_entry.text().strip()
        network = self.network.currentText()
        entered = self.secret_key_entry.text().strip()
        self.secret_key_entry.clear()
        self.secret_key_entry.setEchoMode(QLineEdit.Password)
        self.password_toggle_btn.setText("Show")
        if not valid_account(account):
            self._update_info("Enter a valid Stellar public account ID.", "red")
            return
        # Optional proof of matching key material only. No signing authority,
        # and no credential is passed to a controller, worker, or provider.
        if entered:
            try:
                if Keypair.from_secret(entered).public_key != account:
                    raise ValueError
            except Exception:
                self._update_info("The supplied key does not match this public account.", "red")
                return
            finally:
                del entered
        self.login_button.setEnabled(False)
        self.account_id_entry.setEnabled(False)
        self.secret_key_entry.setEnabled(False)
        self.network.setEnabled(False)
        self.remember_me.setEnabled(False)
        self.network_status_label.setText("Checking selected Stellar network…")
        self._worker = AccountWorker(self._fetch, account, network)
        self._worker.signals.finished.connect(self._complete_login)
        QtCore.QThreadPool.globalInstance().start(self._worker)

    @QtCore.Slot(object, str)
    def _complete_login(self, snapshot, error):
        self._worker = None
        for widget in (self.login_button, self.account_id_entry, self.secret_key_entry,
                       self.network, self.remember_me):
            widget.setEnabled(True)
        if error:
            self.network_status_label.setText("Account connection unavailable")
            self._update_info(error, "red")
            return
        try:
            self._save_user_settings()
        except OSError:
            self.network_status_label.setText("Could not save public address preference.")
        if getattr(self.controller, "_closing", False):
            return
        try:
            self.controller.open_account(snapshot)
        except Exception:
            self._update_info("Could not open StellarBot workspace. Reconnect and try again.", "red")

    # ------------------------------------------------------------------
    # Account Creation
    # ------------------------------------------------------------------
    def _create_new_account(self) -> None:
        self._update_info("Create or recover your account with a trusted wallet, then enter its public address here. Local key export is disabled.", "red")

    def _save_account_to_csv(self, account_id: str, secret_key: str) -> None:
        raise RuntimeError("Plaintext wallet export is disabled.")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _save_user_settings(self) -> None:
        SettingsManager.save_settings({"remember_me": self.remember_me.isChecked(), "account_id": self.account_id_entry.text() if self.remember_me.isChecked() else ""})

    def _toggle_password_visibility(self) -> None:
        """Show/Hide the secret key."""
        if self.secret_key_entry.echoMode() == QtWidgets.QLineEdit.Password:
            self.secret_key_entry.setEchoMode(QtWidgets.QLineEdit.Normal)
            self.password_toggle_btn.setText("Hide")
        else:
            self.secret_key_entry.setEchoMode(QtWidgets.QLineEdit.Password)
            self.password_toggle_btn.setText("Show")

    def _update_info(self, text: str, color: str = "black") -> None:
        """Display status message."""
        self.info_label.setText(text)
        self.info_label.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 13px;")


class AccountWorkerSignals(QtCore.QObject):
    finished = QtCore.Signal(object, str)


class AccountWorker(QtCore.QRunnable):
    def __init__(self, fetch, account, network):
        super().__init__()
        self.fetch, self.account, self.network = fetch, account, network
        self.signals = AccountWorkerSignals()

    def run(self):
        try:
            result = self.fetch(self.account, self.network)
            if result.account_id != self.account or result.network != self.network:
                raise ObservationError("Account or network did not match.")
        except ObservationError as exc:
            self.signals.finished.emit(None, str(exc))
        except Exception:
            self.signals.finished.emit(None, "The selected Stellar network is unavailable.")
        else:
            self.signals.finished.emit(result, "")
