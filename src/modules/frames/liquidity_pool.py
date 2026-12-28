"""Original Liquidity Pool view, joined only to verified account pool shares."""
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from PySide6.QtWidgets import QHBoxLayout, QWidget
from src.modules.frames.workspace_ui import RecordPanel, secondary, status_message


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


def reserve_symbol(pool,index):
    raw=reserve(pool,index).get("asset")
    if not isinstance(raw,str):
        return None
    return "XLM" if raw=="native" else raw.split(":",1)[0]


def ownership_percent(pool):
    try:
        mine,total=(Decimal(str(pool.get(key))) for key in ("my_shares","total_shares"))
        if not all(v.is_finite() for v in (mine,total)) or total<=0 or mine<0 or mine>total:
            return None
        return str((mine*100/total).quantize(Decimal("0.000001"),rounding=ROUND_DOWN))+"%"
    except (InvalidOperation,ValueError,TypeError,ArithmeticError):
        return None


class LiquidityPool(RecordPanel):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent, controller, title="Liquidity pools",
            subtitle="Pool identities from this account's verified share balances · estimated reserve shares are not quotes or profit.",
            resource="liquidity", columns=[
                ("Pool ID",lambda r:r.get("id")), ("Type",lambda r:r.get("type")),
                ("My shares",lambda r:r.get("my_shares")), ("Total shares",lambda r:r.get("total_shares")),
                ("Ownership",ownership_percent),
                ("Asset A",lambda r:reserve_symbol(r,0),lambda r:reserve(r,0).get("asset")), ("Pool reserve A",lambda r:reserve(r,0).get("amount")),
                ("Est. my reserve A",lambda r:proportional(r,0)),
                ("Asset B",lambda r:reserve_symbol(r,1),lambda r:reserve(r,1).get("asset")), ("Pool reserve B",lambda r:reserve(r,1).get("amount")),
                ("Est. my reserve B",lambda r:proportional(r,1)),
                ("Fee (bps)",lambda r:r.get("fee_bp")),
            ])
        controls=QWidget()
        row=QHBoxLayout(controls)
        row.setContentsMargins(0,0,0,0)
        row.addWidget(secondary("Portfolio analytics…",self._analytics))
        row.addWidget(secondary("Discover pools…",self._discover))
        row.addWidget(secondary("Create / add liquidity…",self._create_pool))
        row.addWidget(secondary("Withdraw selected…",self._withdraw))
        row.addWidget(secondary("Remove empty trustline…",self._remove_pool))
        self.layout_body.insertWidget(2,controls)

    def _create_pool(self):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        dialog=WalletOperationDialog(self,self.controller,"pool")
        dialog.exec()
        dialog.deleteLater()

    def _analytics(self):
        from src.modules.frames.liquidity_analytics_dialog import LiquidityAnalyticsDialog
        dialog=LiquidityAnalyticsDialog(self,self.controller)
        dialog.exec()
        dialog.deleteLater()

    def _discover(self):
        from src.modules.frames.pool_discovery import PoolDiscovery
        dialog=PoolDiscovery(self,self.controller)
        dialog.exec()
        dialog.deleteLater()

    def _withdraw(self):
        self._selected_action("withdraw")

    def _remove_pool(self):
        self._selected_action("remove_pool")

    def _selected_action(self,kind):
        from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
        selected=self.selected_record()
        if not selected:
            status_message(self.status_label,"Select one verified account pool first.","unavailable")
            return
        dialog=WalletOperationDialog(self,self.controller,kind,pool_id=selected.get("id",""),
                                     first=reserve(selected,0).get("asset") or "",second=reserve(selected,1).get("asset") or "")
        dialog.exec()
        dialog.deleteLater()
