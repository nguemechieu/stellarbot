from PySide6.QtWidgets import QWidget
from src.modules.frames.workspace_ui import style_layout,header,label,secondary


class Preferences(QWidget):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        layout=style_layout(self)
        header(layout,"Preferences","Current session and supported configuration. Credentials never belong in preferences.")
        layout.addWidget(label(f"Network · {controller.network or 'Not connected'}","sectionTitle"))
        layout.addWidget(label(controller.account_id or "No account selected"))
        layout.addWidget(secondary("Open paper research settings",controller.open_research))
        layout.addWidget(secondary("Return to workspace",self.go_back))
        layout.addWidget(secondary("Log out / change account",controller.logout))
        layout.addStretch()

    def go_back(self):
        self.controller.show_frame("Home")
