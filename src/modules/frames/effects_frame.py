"""Original Effects frame, reading bounded connected-account ledger effects."""
from src.modules.frames.workspace_ui import RecordPanel


class EffectsFrame(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Account effects",
            subtitle="Recent Horizon ledger effects for this exact account and network.",
            resource="effects", columns=[
                ("Effect ID",lambda r:r.get("id")), ("Type",lambda r:r.get("type")),
                ("Account",lambda r:r.get("account")), ("Time (UTC)",lambda r:r.get("created_at")),
                ("Amount",lambda r:r.get("amount")), ("Asset code",lambda r:r.get("asset_code")),
                ("Issuer",lambda r:r.get("asset_issuer")),
            ])
        self.effects_table = self.table

    def _populate_effects_table(self):
        self.populate_table()
