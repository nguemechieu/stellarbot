from __future__ import annotations

import csv
import os
import re
from typing import Optional

import requests
from PySide6 import QtWidgets, QtCore
from PySide6.QtWidgets import (
    QGridLayout, QVBoxLayout, QDialog, QLabel,
    QPushButton, QFileDialog, QMessageBox, QCheckBox, QLineEdit
)
from stellar_sdk import Keypair

from src.modules.engine.settings_manager import SettingsManager
from src.modules.engine.smart_bot import SmartBot


# ---------------------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------------------
def is_valid_stellar_secret(secret_key: str) -> bool:
    """Validate the format of a Stellar secret key."""
    return bool(re.match(r"^S[ABCDEFGHIJKLMNOPQRSTUVWXYZ234567]{55}$", secret_key))


def is_valid_stellar_account_id(account_id: str) -> bool:
    """Validate the format of a Stellar account ID."""
    return bool(re.match(r"^G[A-Z2-7]{55}$", account_id))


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
        self.bot: Optional[SmartBot] = getattr(controller, "bot", None)
        self.settings = SettingsManager.load_settings()

        # --- Widgets
        self.account_id_entry = QLineEdit(self)
        self.secret_key_entry = QLineEdit(self)
        self.password_toggle_btn = QPushButton("Show", self)
        self.remember_me = QCheckBox("Remember Me", self)
        self.login_button = QPushButton("Login", self)
        self.create_account_button = QPushButton("Create New Account", self)
        self.network_status_label = QLabel("Checking network...", self)
        self.info_label = QLabel("", self)



        self._init_ui()
        self._restore_settings()

        # Async network check
        QtCore.QTimer.singleShot(100, self._check_network_connectivity)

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
        self.secret_key_entry.setPlaceholderText("Secret-key login disabled")
        self.secret_key_entry.setEnabled(False)
        self.password_toggle_btn.setEnabled(False)
        self.secret_key_entry.setEchoMode(QtWidgets.QLineEdit.Password)
        layout.addWidget(self.secret_key_entry, 2, 1)
        self.password_toggle_btn.clicked.connect(self._toggle_password_visibility)
        layout.addWidget(self.password_toggle_btn, 2, 2)

        layout.addWidget(self.remember_me, 3, 0)
        self.remember_me.setChecked(self.settings.get("remember_me", False))

        layout.addWidget(self.login_button, 4, 1)
        layout.addWidget(self.create_account_button, 4, 0)

        self.login_button.clicked.connect(self._login)
        self.create_account_button.clicked.connect(self._create_new_account)

        self.network_status_label.setStyleSheet("color: orange; font-size: 13px;")
        layout.addWidget(self.network_status_label, 5, 0, 1, 3)

        self.info_label.setStyleSheet("color: red; font-size: 13px;")
        layout.addWidget(self.info_label, 6, 0, 1, 3)



        self.setLayout(layout)


    # ------------------------------------------------------------------
    # Restore Saved Settings
    # ------------------------------------------------------------------
    def _restore_settings(self) -> None:
        if acc := self.settings.get("account_id"):
            self.account_id_entry.setText(acc)

    # ------------------------------------------------------------------
    # Network Check
    # ------------------------------------------------------------------
    def _check_network_connectivity(self) -> None:
        """Check Horizon connectivity asynchronously."""
        def _run_check():
            try:
                r = requests.get("https://horizon.stellar.org/assets", timeout=5)
                return r.status_code == 200
            except Exception:
                return False

        def _update_ui(success: bool):
            if success:
                self.network_status_label.setText("✅ Connected to Stellar Network")
                self.network_status_label.setStyleSheet("color: green;")
            else:
                self.network_status_label.setText("❌ Network Unreachable")
                self.network_status_label.setStyleSheet("color: red;")

        QtCore.QThreadPool.globalInstance().start(QtRunnableTask(_run_check, _update_ui))

    # ------------------------------------------------------------------
    # Login Logic
    # ------------------------------------------------------------------
    def _login(self) -> None:
        self._update_info("Use the supported public-account monitor; secret-key login is disabled.", "red")

    # ------------------------------------------------------------------
    # Account Creation
    # ------------------------------------------------------------------
    def _create_new_account(self) -> None:
        self._update_info("Provisioning is disabled pending secure recovery design.", "red")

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


# ---------------------------------------------------------------------
# Simple thread utility for non-blocking network checks
# ---------------------------------------------------------------------
class QtRunnableTask(QtCore.QRunnable):
    """Run a background task and update UI callback."""

    def __init__(self, func, callback):
        super().__init__()
        self.func = func
        self.callback = callback

    def run(self):
        result = self.func()
        QtCore.QMetaObject.invokeMethod(
            self.callback.__self__, self.callback.__name__,
            QtCore.Qt.QueuedConnection, QtCore.Q_ARG(bool, result)
        )
