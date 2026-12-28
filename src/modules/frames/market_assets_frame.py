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
        self.trust_button = secondary("Add trustline…", self._review_trust)
        self.layout_body.insertWidget(2, self.trust_button)

    def _trusted(self, asset):
        identity = asset_identity(asset)
        balances = self.bot.records.get("balances")
        if balances.state != "ready":
            return "Unavailable"
        return any(asset_identity(row) == identity for row in balances.rows)

    def _review_trust(self):
        record = self.selected_record()
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"trust",code=(record or {}).get("asset_code",""),issuer=(record or {}).get("asset_issuer",""))
        dialog.exec()
        dialog.deleteLater()
        self.load_trusted_assets()

    def _toggle_trustline(self, code, issuer, trusted):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"trust",code=code or "",issuer=issuer or "")
        dialog.exec()
        dialog.deleteLater()

    def load_trusted_assets(self):
        self._last = None
        self.populate_table()

    def populate_market_assets(self):
        self.refresh()
