"""Original Payments frame: public account-scoped payment operations."""
from src.modules.frames.workspace_ui import RecordPanel, asset_identity


class Payments(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Payments",
            subtitle="Recent connected-account payment records · detection is not independent settlement reconciliation.",
            resource="payments", columns=[
                ("Operation ID",lambda r:r.get("id")), ("Type",lambda r:r.get("type")),
                ("From",lambda r:r.get("from") or r.get("funder")),
                ("To",lambda r:r.get("to") or r.get("account")),
                ("Amount",lambda r:r.get("amount") or r.get("starting_balance")),
                ("Asset",asset_identity), ("Time (UTC)",lambda r:r.get("created_at")),
                ("Transaction",lambda r:r.get("transaction_hash")),
                ("Tx successful",lambda r:r.get("transaction_successful")),
            ])
        self.payments_table = self.table
        self.placeholder = self.status_label

    def update_payments_data(self):
        self.refresh()
