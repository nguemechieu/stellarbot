from PySide6.QtWidgets import QFrame
from src.modules.frames.workspace_ui import style_layout,header,label,secondary


class Help(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        layout=style_layout(self)
        header(layout,"Help & security","StellarBot desktop workstation")
        for title,body in (
            ("Account access","Choose Testnet or Mainnet and enter a public G-address. Never reuse a seed previously exposed in a repository."),
            ("Market data","Each market selection includes an exact issuer. Missing or stale observations are marked unavailable."),
            ("Research bot","The existing SmartBot evaluates MACD and RSI on completed candles. Start and stop control research only; live signing is not enabled."),
            ("Transactions","Receive address copying and payment/order reviews never submit a transaction. Independently verify transfers with your wallet."),
        ):
            layout.addWidget(label(title,"sectionTitle"))
            layout.addWidget(label(body))
        layout.addWidget(secondary("Return to workspace",lambda:controller.show_frame("Home")))
        layout.addStretch()
