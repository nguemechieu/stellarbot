from importlib.metadata import version,PackageNotFoundError
from PySide6.QtWidgets import QFrame,QLabel
from stellarbot_app.brand import brand_icon
from src.modules.frames.workspace_ui import style_layout,header,label,secondary


class About(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        layout=style_layout(self)
        logo=QLabel()
        logo.setPixmap(brand_icon().pixmap(96,96))
        layout.addWidget(logo)
        try:
            release=version("stellarbot")
        except PackageNotFoundError:
            release="Source checkout"
        header(layout,"StellarBot",f"Version {release} · Stellar trading workstation")
        layout.addWidget(label("Python and PySide6 · Apache-2.0 · independent project, not an official Stellar Development Foundation product."))
        layout.addWidget(label("Public observations and deterministic paper research. No live transaction authority in this candidate."))
        layout.addWidget(secondary("Return to workspace",lambda:controller.show_frame("Home")))
        layout.addStretch()
