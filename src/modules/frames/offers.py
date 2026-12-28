"""Account's existing Stellar offers, never synthetic changes or trade signals."""
from src.modules.frames.workspace_ui import RecordPanel, asset_identity


class Offers(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Active offers",
            subtitle="Open offers belonging to the connected account · amounts and prices are provider observations.",
            resource="offers", columns=[
                ("Offer ID",lambda r:r.get("id")),
                ("Selling",lambda r:asset_identity(r.get("selling"))),
                ("Buying",lambda r:asset_identity(r.get("buying"))),
                ("Price",lambda r:r.get("price")),
                ("Amount",lambda r:r.get("amount")),
                ("Seller",lambda r:r.get("seller")),
                ("Modified ledger",lambda r:r.get("last_modified_ledger")),
            ])
        self.placeholder = self.status_label

    def _show_offer_details(self,*_args):
        self.show_details()
