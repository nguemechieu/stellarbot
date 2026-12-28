"""Original Account Assets frame, using shared account-scoped records."""
from src.modules.frames.workspace_ui import RecordPanel, asset_identity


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

    def _show_asset_details(self, *_args):
        self.show_details()
