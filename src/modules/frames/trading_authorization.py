"""In-workspace authorization. No transaction or network request originates here."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout
from stellar_sdk import Keypair

from src.modules.engine.session_signing import SessionSigner
from src.modules.frames.workspace_ui import label, secondary, status_message


class TradingAuthorizationDialog(QDialog):
    """Bind a masked local credential or explicit consent to the connected wallet."""

    def __init__(self, parent, network, account, *, existing=False):
        super().__init__(parent)
        self.network, self.account = network, account
        self.existing = existing
        self._candidate = None
        self.approved=False
        self.setWindowTitle("Enable manual trading")
        self.setObjectName("tradingAuthorization")
        self.setStyleSheet("""
            QDialog#tradingAuthorization { background:#0D1725; }
            QCheckBox { color:#E4EEF9; spacing:8px; font-weight:600; }
        """)
        self.setMinimumWidth(430)
        self.setMaximumWidth(580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,16,18,16)
        layout.setSpacing(9)
        layout.addWidget(label("Enable trading", "workspaceHeading"))
        self.scope_label=label(f"{network.upper()} · {account[:28]}\n{account[28:]}", "workspaceChip")
        self.scope_label.setToolTip(account)
        self.scope_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.scope_label)
        if existing:
            layout.addWidget(label(
                "Your verified local signing session is still active. Enable manual orders for its remaining time. "
                "You do not need to enter your secret again."))
        else:
            layout.addWidget(label(
                "This wallet is connected, but its signing key is not unlocked. Enter your matching secret locally "
                "to enable trading for up to 15 minutes. Your workspace stays open and the key is never saved."))
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setAccessibleName("Stellar secret key")
        self.secret.setPlaceholderText("Matching Stellar secret key")
        layout.addWidget(self.secret)
        self.secret.setVisible(not existing)
        self.secret.setEnabled(not existing)
        self.consent=QCheckBox("Authorize real Mainnet manual orders" if network=="mainnet"
                               else "Authorize Testnet manual orders")
        self.consent.setAccessibleName("Authorize manual trading")
        layout.addWidget(self.consent)
        layout.addWidget(label(
            "Each Place Order click remains a separate authorization. No bot starts and no order is sent now. "
            "Existing limit offers may remain open after the signer is locked."))
        self.status=label("", "workspaceStatus")
        self.status.hide()
        layout.addWidget(self.status)
        buttons=QHBoxLayout()
        buttons.addStretch()
        self.cancel=secondary("Cancel",self.reject)
        self.enable=QPushButton("Enable trading")
        self.enable.setDefault(False)
        self.enable.setAutoDefault(False)
        self.enable.clicked.connect(self._approve)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.enable)
        layout.addLayout(buttons)
        self.secret.textChanged.connect(self._update)
        self.consent.toggled.connect(self._update)
        self._update()

    def _update(self,*_):
        self.enable.setEnabled(self.consent.isChecked() and (self.existing or bool(self.secret.text().strip())))

    def _approve(self):
        if not self.enable.isEnabled():
            return
        if not self.existing:
            key_text=self.secret.text().strip()
            self.secret.clear()
            try:
                key=Keypair.from_secret(key_text)
                self._candidate=SessionSigner(key,self.network,self.account,mainnet_manual=self.network=="mainnet")
            except Exception:
                # Never echo provider, key parser, secret, or traceback.
                status_message(self.status,"The key does not match this connected wallet. No signing authority granted.","unavailable")
                self.status.show()
                return
            finally:
                del key_text
        self.approved=True
        self.accept()

    def take_candidate(self):
        candidate=self._candidate
        self._candidate=None
        return candidate

    def clear(self):
        self.secret.clear()
        if self._candidate is not None:
            self._candidate.revoke()
            self._candidate=None

    def reject(self):
        self.approved=False
        self.clear()
        super().reject()
