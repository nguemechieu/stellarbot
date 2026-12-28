"""Original Liquidity Pool view, joined only to verified account pool shares."""
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from src.modules.frames.workspace_ui import RecordPanel, secondary


def reserve(pool, index):
    rows = pool.get("reserves", [])
    return rows[index] if isinstance(rows,list) and len(rows)>index and isinstance(rows[index],dict) else {}


def proportional(pool,index):
    try:
        my, total, amount = (Decimal(str(v)) for v in (
            pool.get("my_shares"), pool.get("total_shares"), reserve(pool,index).get("amount")))
        if total <= 0 or my < 0 or my > total or amount < 0 or not all(v.is_finite() for v in (my,total,amount)):
            return None
        return str((amount*my/total).quantize(Decimal("0.0000001"), rounding=ROUND_DOWN))
    except (InvalidOperation, ValueError, TypeError, ArithmeticError):
        return None


class LiquidityPool(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Liquidity pools",
            subtitle="Pool identities from this account's verified share balances · estimated reserve shares are not quotes or profit.",
            resource="liquidity", columns=[
                ("Pool ID",lambda r:r.get("id")), ("Type",lambda r:r.get("type")),
                ("My shares",lambda r:r.get("my_shares")), ("Total shares",lambda r:r.get("total_shares")),
                ("Asset A",lambda r:reserve(r,0).get("asset")), ("Pool reserve A",lambda r:reserve(r,0).get("amount")),
                ("Est. my reserve A",lambda r:proportional(r,0)),
                ("Asset B",lambda r:reserve(r,1).get("asset")), ("Pool reserve B",lambda r:reserve(r,1).get("amount")),
                ("Est. my reserve B",lambda r:proportional(r,1)),
                ("Fee (bps)",lambda r:r.get("fee_bp")),
            ])
        self.layout_body.insertWidget(2,secondary("Create / add liquidity…",self._create_pool))

    def _create_pool(self):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"pool")
        dialog.exec()
        dialog.deleteLater()
