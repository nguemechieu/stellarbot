from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace
import time

import pytest
from stellar_sdk import Asset, Keypair, LiquidityPoolAsset
from stellarbot_app.market_watchlist import WatchReport, WatchRow, pair_text
from stellarbot_app.portfolio_risk import PortfolioError, build_exposure
from stellarbot_app.public_account import AccountSnapshot, Balance
from stellarbot_app.wallet_operations import WalletOperationError
from src.modules.engine.workspace_records import WorkspaceRecords

ACCOUNT = Keypair.from_raw_ed25519_public_key(bytes([1])*32).public_key
ISSUER = Keypair.from_raw_ed25519_public_key(bytes([2])*32).public_key
OTHER = Keypair.from_raw_ed25519_public_key(bytes([3])*32).public_key
TOKEN = "USDC:"+ISSUER
POOL = LiquidityPoolAsset(Asset.native(), Asset("USDC",ISSUER)).liquidity_pool_id
NOW = datetime(2026,12,28,12,0,tzinfo=timezone.utc)


def native(amount="10"):
    return Balance("XLM","",D(amount),None,"native",selling_liabilities=D("1"))


def credit(amount="20", issuer=ISSUER, code="USDC"):
    return Balance(code,issuer,D(amount),False,"credit_alphanum4",buying_liabilities=D("2"))


def shares(amount="5"):
    return Balance("Pool share",POOL,D(amount),None,"liquidity_pool_shares")


def snapshot(*balances, stamp=NOW):
    return AccountSnapshot(ACCOUNT,"testnet",42,stamp,balances)


def pool(**kwargs):
    return dict({"id":POOL,"type":"constant_product","fee_bp":30,"total_shares":"100",
                 "my_shares":"5","total_trustlines":"3","reserves":[
                    {"asset":"native","amount":"1000"},{"asset":TOKEN,"amount":"200"}]},**kwargs)


def scanner(network,pairs):
    return WatchReport(network,43,NOW,tuple(WatchRow(pair_text(p),"READY",NOW,D("1"),D("3"),D("2"),D("10000"))
                                              for p in pairs))


def exposure(*balances, **kwargs):
    kwargs.setdefault("scanner",scanner)
    kwargs.setdefault("clock",lambda: NOW)
    return build_exposure(snapshot(*balances),**kwargs)


def test_exact_issuer_aggregation_and_lp_not_double_counted():
    result = exposure(native(),credit(),credit("3",OTHER),shares(),
                      pool_records=(pool(),),pool_observed_at=NOW)
    rows={row.asset:row for row in result.rows}
    assert result.complete and result.total_value==result.priced_subtotal==D("126")
    assert rows["XLM"].balance==10 and rows["XLM"].pool_underlying==50
    assert rows[TOKEN].balance==20 and rows[TOKEN].pool_underlying==10
    assert rows[TOKEN].authorized is False and rows[TOKEN].buying_liabilities==2
    assert rows["USDC:"+OTHER].pool_underlying==0
    assert rows["XLM"].selling_liabilities==1 and result.priced_count==3
    assert result.largest_weight==D("60")/126 or abs(result.largest_weight-D("60")/126)<D("1e-27")
    assert abs(result.concentration_hhi - ((D(60)/126)**2*2+(D(6)/126)**2))<D("1e-27")
    assert result.stress_loss==D("6.6")
    assert result.market_ledger==43 and result.network=="testnet"


@pytest.mark.parametrize("records,stamp",[
    ((),NOW),((pool(my_shares="4"),),NOW),((pool(),pool()),NOW),
    ((pool(),),NOW-timedelta(seconds=1)),((pool(),),None),
    ((pool(total_shares="4"),),NOW),((pool(fee_bp=50),),NOW),
])
def test_missing_stale_or_mismatched_pool_preserves_only_known_subtotal(records,stamp):
    result=exposure(native(),credit(),shares(),pool_records=records,pool_observed_at=stamp)
    assert not result.complete and result.priced_subtotal==50
    assert result.total_value is result.largest_weight is result.concentration_hhi is result.stress_loss is None
    assert result.unresolved_pools[0][0]==POOL and all(row.weight is None for row in result.rows)


@pytest.mark.parametrize("state",["EMPTY","ONE_SIDED","CROSSED","UNAVAILABLE","NOT_SCANNED"])
def test_unpriced_market_never_becomes_zero(state):
    def read(network,pairs):
        return WatchReport(network,43,NOW,tuple(WatchRow(pair_text(p),state,NOW) for p in pairs))
    report=exposure(native(),credit(),scanner=read)
    assert report.priced_subtotal==10 and not report.complete
    assert report.rows[0].value is None and report.rows[0].price_state==state


@pytest.mark.parametrize("mutate",[
    lambda r:replace(r,network="mainnet"),
    lambda r:replace(r,ledger=41),
    lambda r:replace(r,ledger_closed_at=NOW-timedelta(seconds=121)),
    lambda r:replace(r,rows=(replace(r.rows[0],pair=("USDC:"+OTHER,"XLM")),)),
    lambda r:replace(r,rows=r.rows*2),
    lambda r:replace(r,rows=(replace(r.rows[0],observed_at=NOW-timedelta(seconds=1)),)),
    lambda r:replace(r,rows=(replace(r.rows[0],midpoint=D("NaN")),)),
    lambda r:replace(r,rows=(replace(r.rows[0],spread_bps=None),)),
])
def test_market_provenance_and_numeric_validation(mutate):
    report=exposure(native("0"),credit(),scanner=lambda n,p:mutate(scanner(n,p)))
    assert not report.complete and report.priced_subtotal is None
    assert report.rows[0].price_state=="UNAVAILABLE"


def test_bounded_scan_and_explicitly_unscanned_assets():
    called=[]
    def read(network,pairs):
        called.extend(pairs)
        return scanner(network,pairs)
    report=exposure(native(),*(credit("1",code=f"T{i}") for i in range(9)),scanner=read)
    assert len(called)==8 and report.priced_count==9
    assert sum(row.price_state=="NOT_SCANNED" for row in report.rows)==1
    assert not report.complete and report.priced_subtotal==26


def test_quote_only_and_empty_portfolio_require_no_provider():
    def read(*args):
        pytest.fail("Quote unit and empty positions need no market price.")
    result=exposure(native(),scanner=read)
    assert result.total_value==10 and result.largest_weight==result.concentration_hhi==1 and result.stress_loss==0
    empty=exposure(native("0"),shares("0"),scanner=read)
    assert empty.complete and empty.total_value==0 and empty.largest_weight is None


def test_custom_quote_and_scanner_failure():
    report=exposure(native(),credit(),quote=TOKEN)
    assert report.total_value==40 and report.stress_loss==2
    assert [row.price_state for row in report.rows]==["QUOTE_UNIT","READY"]
    def unavailable(*args):
        raise WalletOperationError("Network unavailable.")
    assert exposure(native(),credit(),scanner=unavailable).priced_subtotal==10
    with pytest.raises(PortfolioError,match="PUBLIC_ISSUER"):
        exposure(native(),quote="USD")


@pytest.mark.parametrize("value",[
    snapshot(native(),stamp=NOW-timedelta(seconds=121)),
    snapshot(native(),stamp=NOW+timedelta(seconds=6)),
    snapshot(native(),stamp=NOW.replace(tzinfo=None)),
    snapshot(native(),native()),snapshot(credit()),snapshot(native("-1")),
    snapshot(native(),credit(issuer="invalid")),
    snapshot(native(),replace(credit(),selling_liabilities=D("NaN"))),
    snapshot(native(),shares(),shares()),
    replace(snapshot(native()),account_id="invalid"),
    replace(snapshot(native()),network="other"),
])
def test_account_scope_and_freshness(value):
    with pytest.raises(PortfolioError):
        build_exposure(value,clock=lambda:NOW,scanner=scanner)


def test_observation_expiring_during_acquisition():
    times=iter((NOW,NOW+timedelta(seconds=119),NOW+timedelta(seconds=121)))
    with pytest.raises(PortfolioError,match="stale"):
        build_exposure(snapshot(native(),credit()),clock=lambda:next(times),scanner=scanner)


def test_actual_risk_frame_access_and_read_only_dialog(monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from src.modules.frames import portfolio_exposure as ui
    from src.modules.frames.risk_management import RiskManagement
    app=QApplication.instance() or QApplication([])
    now=datetime.now(timezone.utc)
    bot=SimpleNamespace(snapshot=snapshot(native(),stamp=now),records=WorkspaceRecords())
    bot.records.ready("balances",[])
    controller=SimpleNamespace(bot=bot,network="testnet",account_id=ACCOUNT,
                               offline=False,open_research=lambda:None)
    frame=RiskManagement(controller=controller)
    seen=[]
    original=ui.PortfolioExposureDialog
    def dialog(parent, c):
        instance=original(parent,c)
        seen.append(instance)
        QTimer.singleShot(0,instance.close)
        return instance
    monkeypatch.setattr(ui,"PortfolioExposureDialog",dialog)
    frame.portfolio_button.click()
    assert len(seen)==1
    d=original(frame,controller)
    d.refresh_button.click()
    deadline=time.monotonic()+3
    while d.report is None and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert d.report is not None
    result=d.report
    assert "Complete total: 10.0000000" in d.summary.text()
    assert d.table.rowCount()==1 and d.table.item(0,0).text()=="XLM"
    d.quote.setText(TOKEN)
    assert d.table.rowCount()==0 and d.report is None
    d.quote.setText("XLM")
    d._completed(result,"")
    assert d.report is result
    controller.bot=None
    assert not d._validate_display() and d.table.rowCount()==0
    d.close()
    frame.close()
    app.processEvents()

