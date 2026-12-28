"""Original History tab displays real recent trades, not example filled orders."""
from src.modules.frames.workspace_ui import RecordPanel


def leg(row, prefix):
    code, issuer = row.get(prefix+"_asset_code"), row.get(prefix+"_asset_issuer")
    if row.get(prefix+"_asset_type") == "native":
        return "XLM"
    return f"{code}:{issuer}" if code and issuer else "—"


class OrdersHistory(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Trade history",
            subtitle="Recent Horizon trade records · exact base/counter assets; not an exhaustive order ledger or realized profit calculation.",
            resource="trades", columns=[
                ("Trade ID",lambda r:r.get("id")), ("Ledger close",lambda r:r.get("ledger_close_time")),
                ("Base asset",lambda r:leg(r,"base")), ("Base amount",lambda r:r.get("base_amount")),
                ("Counter asset",lambda r:leg(r,"counter")), ("Counter amount",lambda r:r.get("counter_amount")),
                ("Base seller",lambda r:r.get("base_is_seller")),
                ("Base account",lambda r:r.get("base_account")), ("Counter account",lambda r:r.get("counter_account")),
                ("Base offer",lambda r:r.get("base_offer_id")), ("Counter offer",lambda r:r.get("counter_offer_id")),
            ])
