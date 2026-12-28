"""Original Account Assets frame, using shared account-scoped records."""
from PySide6.QtWidgets import QHBoxLayout, QWidget
from src.modules.frames.workspace_ui import RecordPanel, asset_identity, secondary, status_message


class AssetsFrame(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Account assets",
            subtitle="Exact on-chain balances and trustlines · observed balance is not spendability.",
            resource="balances", columns=[
                ("Asset", asset_identity), ("Balance", lambda r:r.get("balance")),
                ("Type", lambda r:r.get("asset_type")),
                ("Trustline limit", lambda r:r.get("limit")),
                ("Authorized", lambda r:r.get("is_authorized")),
                ("Sell liabilities", lambda r:r.get("selling_liabilities")),
                ("Buy liabilities", lambda r:r.get("buying_liabilities")),
            ])
        self.placeholder = self.status_label
        controls=QWidget()
        row=QHBoxLayout(controls)
        row.setContentsMargins(0,0,0,0)
        row.addWidget(secondary("Add trustline…",self._add_trustline))
        row.addWidget(secondary("Remove unused trustline…",self._remove_trustline))
        row.addStretch(1)
        self.layout_body.insertWidget(2,controls)

    def _add_trustline(self):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"trust")
        dialog.exec()
        dialog.deleteLater()

    def _remove_trustline(self):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        selected=self.selected_record()
        if not selected or selected.get("asset_type")=="native":
            status_message(self.status_label,"Select an issued asset or empty pool-share trustline.","unavailable")
            return
        if selected.get("asset_type")=="liquidity_pool_shares":
            dialog=WalletOperationDialog(self,self.controller,"remove_pool",pool_id=selected.get("liquidity_pool_id",""))
        else:
            dialog=WalletOperationDialog(self,self.controller,"remove",code=selected.get("asset_code",""),issuer=selected.get("asset_issuer",""))
        dialog.exec()
        dialog.deleteLater()

    def _show_asset_details(self, *_args):
        self.show_details()
