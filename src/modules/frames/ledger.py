"""Original Ledger tab: network ledger evidence; duplicate account headings consolidated."""
from src.modules.frames.workspace_ui import RecordPanel


class Ledger(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Stellar ledger",
            subtitle="Recent closed ledgers on the selected network · account-specific activity remains in Effects, Transactions, Offers and Payments.",
            resource="ledger", columns=[
                ("Sequence",lambda r:r.get("sequence")), ("Closed at (UTC)",lambda r:r.get("closed_at")),
                ("Successful txs",lambda r:r.get("successful_transaction_count")),
                ("Failed txs",lambda r:r.get("failed_transaction_count")),
                ("Operations",lambda r:r.get("operation_count")),
                ("Base fee (stroops)",lambda r:r.get("base_fee_in_stroops")),
                ("Base reserve (stroops)",lambda r:r.get("base_reserve_in_stroops")),
                ("Ledger hash",lambda r:r.get("hash")),
            ])
