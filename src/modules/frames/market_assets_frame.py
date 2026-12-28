"""Original market asset catalog, with issuer-qualified asset identity."""
from src.modules.frames.workspace_ui import RecordPanel, asset_identity, secondary, status_message


class MarketAssetsFrame(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Market assets",
            subtitle="Horizon catalog · exact issuer, supply and account counts · listings do not imply verification.",
            resource="market_assets", columns=[
                ("Asset", asset_identity),
                ("Issuer", lambda r:r.get("asset_issuer")),
                ("Supply", lambda r:r.get("amount")),
                ("Accounts", lambda r:r.get("num_accounts")),
                ("Trusted by account", self._trusted),
            ])
        self.trust_button = secondary("Trust / untrust review", self._review_trust)
        self.trust_button.setEnabled(False)
        self.table.itemSelectionChanged.connect(lambda: self.trust_button.setEnabled(self.selected_record() is not None))
        self.layout_body.insertWidget(2, self.trust_button)

    def _trusted(self, asset):
        identity = asset_identity(asset)
        balances = self.bot.records.get("balances")
        if balances.state != "ready":
            return "Unavailable"
        return any(asset_identity(row) == identity for row in balances.rows)

    def _review_trust(self):
        record = self.selected_record()
        if record is not None:
            self._toggle_trustline(record.get("asset_code"), record.get("asset_issuer"), self._trusted(record))

    def _toggle_trustline(self, code, issuer, trusted):
        status_message(self.status_label, f"Review {code}:{issuer} · current trustline: {trusted}. Wallet authorization required before a change; no transaction submitted.", "unavailable")

    def load_trusted_assets(self):
        self._last = None
        self.populate_table()

    def populate_market_assets(self):
        self.refresh()
