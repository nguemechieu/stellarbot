"""Account's existing Stellar offers with explicit wallet-authorized management."""
from PySide6.QtWidgets import QHBoxLayout
from src.modules.frames.workspace_ui import RecordPanel, asset_identity, secondary, status_message
from stellarbot_app.dex_orders import parse_offer
from stellarbot_app.wallet_operations import WalletOperationError


def symbol(row, key):
    return asset_identity(row.get(key)).split(":",1)[0]


class Offers(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Active offers",
            subtitle="Open offers belonging to the connected account · price is buying units per selling unit.",
            resource="offers", columns=[
                ("Offer ID",lambda r:r.get("id")),
                ("Selling",lambda r:symbol(r,"selling"),lambda r:asset_identity(r.get("selling"))),
                ("Buying",lambda r:symbol(r,"buying"),lambda r:asset_identity(r.get("buying"))),
                ("Price",lambda r:r.get("price")),
                ("Remaining selling",lambda r:r.get("amount")),
                ("Seller",lambda r:r.get("seller")),
                ("Modified ledger",lambda r:r.get("last_modified_ledger")),
            ])
        self.placeholder = self.status_label
        row=QHBoxLayout()
        row.addWidget(secondary("Amend selected…",lambda:self._manage("amend")))
        row.addWidget(secondary("Cancel selected…",lambda:self._manage("cancel")))
        row.addWidget(secondary("Execution monitor",self._open_monitor))
        row.addStretch()
        self.layout_body.insertLayout(2,row)

    def _open_monitor(self):
        from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog
        dialog=ExecutionMonitorDialog(self,self.controller)
        dialog.exec()
        dialog.deleteLater()

    def _manage(self,kind):
        if self.controller.bot is not self.bot or getattr(self.controller,"offline",False):
            status_message(self.status_label,"Offer management requires the active online account.","unavailable")
            return
        try:
            offer=parse_offer(self.selected_record(),self.controller.account_id)
        except WalletOperationError as exc:
            status_message(self.status_label,str(exc),"unavailable")
            return
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,kind,selected_offer=offer)
        dialog.exec()
        dialog.deleteLater()

    def _show_offer_details(self,*_args):
        self.show_details()

