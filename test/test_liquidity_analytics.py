import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from stellar_sdk import Asset, Keypair, LiquidityPoolAsset

from stellarbot_app import liquidity_analytics as analytics
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError

ACCOUNT = Keypair.from_raw_ed25519_seed(bytes(32)).public_key
ISSUER = Keypair.from_raw_ed25519_seed(bytes([1])*32).public_key
POOL = LiquidityPoolAsset(Asset.native(), Asset("USDC", ISSUER)).liquidity_pool_id
TOKEN = "USDC:"+ISSUER
STAMP = "2026-12-28T00:00:00Z"


def pool(a="1000", b="200", shares="100"):
    return {"id":POOL,"type":"constant_product","fee_bp":30,"total_shares":shares,
            "total_trustlines":"1","reserves":[{"asset":"native","amount":a},{"asset":TOKEN,"amount":b}]}


def row(kind, cursor, **extra):
    return {"account":ACCOUNT,"type":kind,"paging_token":cursor,"created_at":STAMP,**extra}


def amounts(a,b):
    return [{"asset":"native","amount":a},{"asset":TOKEN,"amount":b}]


def records():
    return [
        row("liquidity_pool_withdrew","300-1",liquidity_pool=pool(),shares_redeemed="5",reserves_received=amounts("55","11")),
        row("liquidity_pool_deposited","200-1",liquidity_pool=pool(),shares_received="10",reserves_deposited=amounts("100","20")),
        row("account_created","100-1"),
    ]


class Response:
    status_code=200
    def __init__(self, payload):
        self.payload=payload
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def iter_content(self,*args):
        yield json.dumps(self.payload).encode()


def provider(effects=None, shares="5", changed=False, unavailable_pool=False):
    effects=records() if effects is None else effects
    def get(url, **kwargs):
        params=kwargs.get("params") or {}
        if url.endswith("/effects"):
            if params["limit"]==1 and changed:
                return Response({"_embedded":{"records":[row("account_credited","400-1")]}})
            result=[r for r in effects if not params.get("cursor") or analytics._cursor(r["paging_token"])<analytics._cursor(params["cursor"])]
            return Response({"_embedded":{"records":result[:params["limit"]]}})
        if url.endswith("/"+ACCOUNT):
            return Response({"account_id":ACCOUNT,"last_modified_ledger":900,"balances":[{"asset_type":"liquidity_pool_shares","balance":shares,"liquidity_pool_id":POOL}]})
        if url.endswith("/"+POOL):
            if unavailable_pool:
                return Response({})
            return Response(pool("800","400"))
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES["testnet"],"history_latest_ledger":1000})
        raise AssertionError(url)
    return get


def fetch(**kwargs):
    return analytics.fetch_portfolio("testnet",ACCOUNT,getter=provider(**kwargs))


def test_reconciled_weighted_basis_and_pool_rate_performance():
    report=fetch()
    assert report.history_complete and report.scanned_effects==3
    assert [f.kind for f in report.flows]==["DEPOSIT","WITHDRAW"]
    p=report.positions[0]
    assert p.state=="RECONCILED"
    assert (p.basis_a,p.basis_b,p.basis_quote)==(50,10,20)
    assert (p.reserve_a,p.reserve_b,p.value_quote)==(40,20,40)
    assert (p.realized_quote,p.unrealized_quote,p.hold_difference_quote)==(2,20,5)


@pytest.mark.parametrize("kwargs",[
    {"effects":records()[:2]},
    {"shares":"6"},
    {"changed":True},
    {"effects":[row("liquidity_pool_revoked","400-1",liquidity_pool=pool()),*records()]},
    {"effects":[row("liquidity_pool_new_unknown","400-1"),*records()]},
])
def test_incomplete_or_mismatched_never_estimates_basis_or_profit(kwargs):
    p=fetch(**kwargs).positions[0]
    assert p.state=="PARTIAL"
    assert p.basis_quote is None and p.realized_quote is None and p.unrealized_quote is None


def test_current_pool_unavailable_keeps_only_reconciled_history():
    p=fetch(unavailable_pool=True).positions[0]
    assert p.state=="RECONCILED"
    assert p.realized_quote==2 and p.value_quote is None and p.unrealized_quote is None


def test_wrong_scope_duplicate_cursor_and_malformed_effect():
    for bad in [dict(records()[0],account=ISSUER),dict(records()[0],type=None)]:
        report=fetch(effects=[bad,*records()[1:]])
        assert not report.history_complete
    report=fetch(effects=[records()[0],records()[0],*records()[1:]])
    assert not report.history_complete


def test_exact_asset_and_amount_validation():
    deposit=records()[1]
    for replacement in [
        {"reserves_deposited":[{"asset":"native","amount":"100"},{"asset":"USDC:"+ACCOUNT,"amount":"20"}]},
        {"shares_received":"0"},
        {"reserves_deposited":None},
        {"created_at":"invalid"},
        {"liquidity_pool":None},
    ]:
        with pytest.raises(WalletOperationError):
            analytics.parse_flow(dict(deposit,**replacement))


def test_final_empty_pool_withdrawal():
    deposit=analytics.parse_flow(records()[1])
    withdrawal=analytics.parse_flow(row("liquidity_pool_withdrew","400-1",liquidity_pool=pool("0","0","0"),shares_redeemed="10",reserves_received=amounts("120","24")))
    result=analytics.calculate_positions([deposit,withdrawal],{}, {},True)[0]
    assert result.shares==0 and result.basis_quote==0 and result.realized_quote==8
    assert result.unrealized_quote==0


def test_unsupported_network_and_wrong_network():
    with pytest.raises(WalletOperationError):
        analytics.fetch_portfolio("invalid",ACCOUNT,getter=provider())
    with pytest.raises(WalletOperationError):
        analytics.fetch_portfolio("mainnet",ACCOUNT,getter=provider())


def test_dialog_renders_and_rejects_changed_account(monkeypatch,tmp_path):
    from PySide6.QtWidgets import QApplication, QFileDialog
    from src.modules.frames.liquidity_analytics_dialog import LiquidityAnalyticsDialog
    app=QApplication.instance() or QApplication([])
    controller=SimpleNamespace(network="testnet",account_id=ACCOUNT,bot=object(),offline=False)
    dialog=LiquidityAnalyticsDialog(None,controller)
    report=fetch()
    dialog._complete((report,""),"")
    assert dialog.positions.rowCount()==1
    assert dialog.activity.rowCount()==2
    assert dialog.positions.item(0,0).text()=="XLM/USDC"
    assert ISSUER in dialog.positions.item(0,0).toolTip()
    dialog.positions.selectRow(0)
    dialog._detail()
    assert POOL in dialog.details.toPlainText()
    assert dialog.export.isEnabled()
    path=tmp_path / 'portfolio.json'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(path),'JSON'))
    dialog._export()
    data=json.loads(path.read_text())
    assert data['account']==ACCOUNT and Decimal(data['positions'][0]['realized_quote'])==2
    dialog._export()
    assert json.loads(path.read_text())==data
    controller.account_id=ISSUER
    dialog._complete((report,""),"")
    assert "changed" in dialog.status.text()
    assert dialog.report is None and not dialog.export.isEnabled() and dialog.positions.rowCount()==0
    dialog.close()
