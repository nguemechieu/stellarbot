from PySide6.QtWidgets import QWidget,QMessageBox,QComboBox
from stellarbot_app.workspace_preferences import WorkspacePreferences
from src.modules.engine.credential_vault import CredentialVault,VaultError
from src.modules.frames.workspace_ui import style_layout,header,label,secondary


class Preferences(QWidget):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        layout=style_layout(self)
        header(layout,"Preferences","Current session and supported configuration. Credentials never belong in preferences.")
        layout.addWidget(label(f"Network · {controller.network or 'Not connected'}","sectionTitle"))
        layout.addWidget(label(controller.account_id or "No account selected"))
        layout.addWidget(label("Appearance","sectionTitle"))
        self.appearance=QComboBox()
        self.appearance.setAccessibleName("Desktop appearance")
        self.appearance.addItem("Dark","dark")
        self.appearance.addItem("Light","light")
        self.appearance.setCurrentIndex(self.appearance.findData(WorkspacePreferences().get("appearance","dark")))
        self.appearance.currentIndexChanged.connect(self.change_appearance)
        layout.addWidget(self.appearance)
        layout.addWidget(secondary("Open paper research settings",controller.open_research))
        self.status=label("Workspace preferences are saved locally by network and wallet.")
        layout.addWidget(self.status)
        layout.addWidget(secondary("Reset saved workspace preferences",self.reset_preferences))
        layout.addWidget(secondary("Forget saved secret for this wallet",self.forget_secret))
        layout.addWidget(secondary("Return to workspace",self.go_back))
        layout.addWidget(secondary("Log out / change account",controller.logout))
        layout.addStretch()

    def change_appearance(self):
        self.controller.apply_appearance(self.appearance.currentData())

    def reset_preferences(self):
        if QMessageBox.question(self,"Reset preferences","Reset this wallet's saved workspace selections? The ledger, watchlist, saved credential and other wallets are unchanged.",
                                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
            ok=WorkspacePreferences.from_controller(self.controller).reset_scope()
            self.status.setText("Workspace preferences reset. Reopen the workspace to use defaults." if ok else "Preferences could not be reset.")

    def forget_secret(self):
        if QMessageBox.question(self,"Forget saved secret","Remove the saved secret for this connected wallet from the OS credential vault? Financial records and the current signing session are unchanged.",
                                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
            try:
                CredentialVault.forget(self.controller.network,self.controller.account_id)
                self.status.setText("Saved credential removed.")
            except VaultError as exc:
                self.status.setText(str(exc))

    def go_back(self):
        self.controller.show_frame("Home")
