from __future__ import annotations

from typing import Optional

from PySide6 import QtWidgets, QtCore
from PySide6.QtWidgets import (
    QGridLayout, QVBoxLayout, QDialog, QLabel,
    QPushButton, QFileDialog, QMessageBox, QCheckBox, QLineEdit
)
from stellar_sdk import Keypair, StrKey
from stellarbot_app.public_account import ObservationError, fetch_account, valid_account
from stellarbot_app.brand import brand_icon
from src.modules.frames.workspace_ui import style_layout, label, secondary, status_message

from src.modules.engine.settings_manager import SettingsManager
from src.modules.engine.session_signing import SessionSigner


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
        self._pending_signer = None
        self.network = QtWidgets.QComboBox(self)
        self.network.addItems(["testnet", "mainnet"])
        self.settings = SettingsManager.load_settings()

        # --- Widgets
        self.account_id_entry = QLineEdit(self)
        self.secret_key_entry = QLineEdit(self)
        self.password_toggle_btn = QPushButton("Show", self)
        self.remember_me = QCheckBox("Remember Me", self)
        self.signing_opt_in = QCheckBox("Enable trading with local signing (15 minutes)", self)
        self.mainnet_order_opt_in = QCheckBox("Allow real Mainnet Buy / Sell orders for this session", self)
        self.mainnet_order_opt_in.setAccessibleName("Authorize real Mainnet manual orders")
        self.mainnet_order_opt_in.setToolTip("Only your explicit Place Order click may submit a funded manual order. Not bot authority.")
        self.login_button = QPushButton("Login", self)
        self.create_account_button = QPushButton("Create New Account", self)
        self.network_status_label = QLabel("Select a network and sign in.", self)
        self.info_label = QLabel("", self)



        self._init_ui()
        self._restore_settings()


    # ------------------------------------------------------------------
    # UI Setup
    # ------------------------------------------------------------------
    def _init_ui(self):
        outer=QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(24,18,24,18)
        scroll=QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        canvas=QtWidgets.QWidget(objectName="workspaceBackdrop")
        arrangement=QtWidgets.QVBoxLayout(canvas)
        arrangement.addStretch()
        card=QtWidgets.QFrame(objectName="card")
        card.setMaximumWidth(680)
        layout=QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(30,26,30,26)
        layout.setSpacing(14)
        branding=QtWidgets.QHBoxLayout()
        logo=QLabel()
        logo.setPixmap(brand_icon().pixmap(54,54))
        branding.addWidget(logo)
        heading=QtWidgets.QVBoxLayout()
        heading.addWidget(label("StellarBot","workspaceHeading"))
        sub=label("Sign in to your Stellar workspace")
        sub.setWordWrap(False)
        heading.addWidget(sub)
        branding.addLayout(heading)
        branding.addStretch()
        layout.addLayout(branding)
        layout.addWidget(label("Sign in with a public address for watch-only access, or authorize trading with your matching secret. Keys are never saved."))
        form=QtWidgets.QFormLayout()
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        self.account_id_entry.setPlaceholderText("Public account address (G…)")
        form.addRow("Stellar account",self.account_id_entry)
        self.secret_key_entry.setPlaceholderText("Optional · local verification / signing")
        self.secret_key_entry.setEchoMode(QLineEdit.Password)
        self.password_toggle_btn.setProperty("secondary",True)
        self.password_toggle_btn.clicked.connect(self._toggle_password_visibility)
        secret_row=QtWidgets.QHBoxLayout()
        secret_row.addWidget(self.secret_key_entry,1)
        secret_row.addWidget(self.password_toggle_btn)
        form.addRow("Secret key (optional)",secret_row)
        form.addRow("Network",self.network)
        self.remember_me.setText("Remember public address")
        self.remember_me.setChecked(self.settings.get("remember_me",False))
        form.addRow(self.remember_me)
        form.addRow(self.signing_opt_in)
        form.addRow(self.mainnet_order_opt_in)
        self.network.currentTextChanged.connect(self._sync_trading_options)
        self.signing_opt_in.toggled.connect(self._sync_trading_options)
        self._sync_trading_options()
        layout.addLayout(form)
        self.login_button.clicked.connect(self._login)
        self.account_id_entry.returnPressed.connect(self._login)
        self.secret_key_entry.returnPressed.connect(self._login)
        self.create_account_button.setProperty("secondary",True)
        self.create_account_button.clicked.connect(self._create_new_account)
        layout.addWidget(self.login_button)
        layout.addWidget(self.create_account_button)
        for status in (self.network_status_label,self.info_label):
            status.setObjectName("workspaceStatus")
            status.setWordWrap(True)
            status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            layout.addWidget(status)
        self.info_label.hide()
        layout.addWidget(label("Manual trading requires an active authorized session and your Place Order click. Mainnet spends real assets; limit offers may remain open after logout. Other wallet operations and bots have separate controls. Signing expires after 15 minutes or logout."))
        row=QtWidgets.QHBoxLayout()
        row.addStretch()
        row.addWidget(card,5)
        row.addStretch()
        arrangement.addLayout(row)
        arrangement.addStretch()
        scroll.setWidget(canvas)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Restore Saved Settings
    # ------------------------------------------------------------------
    def _sync_trading_options(self, *_):
        eligible = self.network.currentText()=="mainnet" and self.signing_opt_in.isChecked()
        self.mainnet_order_opt_in.setVisible(self.network.currentText()=="mainnet")
        self.mainnet_order_opt_in.setEnabled(eligible and self._worker is None)
        if not eligible:
            self.mainnet_order_opt_in.setChecked(False)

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
        if self._pending_signer is not None:
            self._pending_signer.revoke()
            self._pending_signer = None
        if self.signing_opt_in.isChecked() and not entered:
            self._update_info("Enter your matching secret to enable local signing, or uncheck the option.", "red")
            return
        if entered:
            try:
                keypair = Keypair.from_secret(entered)
                if keypair.public_key != account:
                    raise ValueError
                if self.signing_opt_in.isChecked():
                    self._pending_signer = SessionSigner(keypair,network,account,mainnet_manual=self.mainnet_order_opt_in.isChecked())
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
        self.signing_opt_in.setEnabled(False)
        self.mainnet_order_opt_in.setEnabled(False)
        self.network_status_label.setText("Checking selected Stellar network…")
        self._worker = AccountWorker(self._fetch, account, network)
        self._worker.signals.finished.connect(self._complete_login)
        QtCore.QThreadPool.globalInstance().start(self._worker)

    @QtCore.Slot(object, str)
    def _complete_login(self, snapshot, error):
        self._worker = None
        for widget in (self.login_button, self.account_id_entry, self.secret_key_entry,
                       self.network, self.remember_me, self.signing_opt_in):
            widget.setEnabled(True)
        self._sync_trading_options()
        signer,self._pending_signer=self._pending_signer,None
        if error:
            if signer is not None:
                signer.revoke()
            self.network_status_label.setText("Account connection unavailable")
            self._update_info(error, "red")
            return
        try:
            self._save_user_settings()
        except OSError:
            self.network_status_label.setText("Could not save public address preference.")
        if getattr(self.controller, "_closing", False) or self.controller.current_frame is not self:
            if signer is not None:
                signer.revoke()
            return
        try:
            self.controller.open_account(snapshot, signing_session=signer)
        except Exception:
            if signer is not None:
                signer.revoke()
            self._update_info("Could not open StellarBot workspace. Reconnect and try again.", "red")

    def revoke_pending_signing(self):
        if self._pending_signer is not None:
            self._pending_signer.revoke()
            self._pending_signer=None
        self.secret_key_entry.clear()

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
        self.info_label.show()
        status_message(self.info_label,text,"unavailable" if color == "red" else "ready")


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

