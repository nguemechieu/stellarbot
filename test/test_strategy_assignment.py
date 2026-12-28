"""Same rule revision from GUI backtest to authorized, mocked execution."""
from dataclasses import asdict, replace
from decimal import Decimal
from time import time
from datetime import datetime, timezone
import json

import pandas as pd
import pytest
from PySide6.QtCore import QDateTime, QTimeZone
from stellar_sdk import Keypair

from stellarbot_app.research import (
    StrategySpec, ResearchError, WindowedStrategy, strategy_signal,
    run_research, assignment_from_report, validate_assignment,
)
from stellarbot_app.workspace_preferences import WorkspacePreferences
from stellarbot_app.execution_monitor import ExecutionEvidence
from stellarbot_app.wallet_operations import WalletOperationError
from src.modules.engine import bot_execution as botx
from src.modules.engine.session_signing import SessionSigner
from src.modules.frames.bot_mandate_dialog import BotMandateDialog
from test_original_workspace import workspace, snapshot, pump
from test_bot_execution import context


def data(issuer, cutoff, network="testnet"):
    return json.dumps({"network":network,"base":{"code":"XLM","issuer":None},
                       "quote":{"code":"USD","issuer":issuer},
                       "interval_seconds":3600,"source":"synthetic not market data",
                       "candles":[{"open_time":cutoff-(49-i)*3600,
                                   "open":price,"high":price,"low":price,
                                   "close":price,"volume":"1000"}
                                  for i,price in enumerate(["1"]*47+["2","2"])]}).encode()


def test_shared_rule_revision_and_no_lookahead():
    spec=StrategySpec("Cross", "sma_cross", fast=2, slow=4)
    closes=[Decimal("1")]*47+[Decimal("2")]
    assert strategy_signal(spec,closes)=="BUY"
    model=WindowedStrategy(spec)
    assert [model.observe(v) for v in closes]==[None]*47+["BUY"]
    assert strategy_signal(spec,[Decimal("2")]*47+[Decimal("1")])=="SELL"
    assert strategy_signal(spec,[Decimal("2")]*48) is None
    with pytest.raises(ResearchError):
        strategy_signal(spec,closes[:-1])
    with pytest.raises(ResearchError):
        strategy_signal(spec,closes[:-1]+["NaN"])
    with pytest.raises(ResearchError):
        replace(spec,fast=5,slow=4).validate()
    assert spec.revision!=replace(spec,fast=3).revision
    issuer=Keypair.random().public_key
    cutoff=int(time())//3600*3600
    report=run_research(data(issuer,cutoff),cutoff,strategy=spec)
    assert report["strategy_revision"]==spec.revision
    assert report["simulated_fill_count"]==1
    assert report["fills"][0]["signal_at"]==report["fills"][0]["filled_at"]==cutoff-3600
    assignment=assignment_from_report(report,"testnet")
    assert validate_assignment(assignment)==spec
    with pytest.raises(ResearchError):
        assignment_from_report(report,"mainnet")
    with pytest.raises(ResearchError):
        assignment_from_report(dict(report,interval_seconds=60),"testnet")
    with pytest.raises(ResearchError):
        validate_assignment(dict(assignment, revision="0"*64))
    # Different MACD parameter sets retain deterministic decisions and revisions.
    macd=StrategySpec("MACD","macd_rsi",entry_rsi=25,exit_rsi=75)
    assert strategy_signal(macd,[Decimal("2")]*48) is None
    assert StrategySpec.from_dict(asdict(macd))==macd


def test_gui_create_backtest_assign_and_existing_live_executor(workspace,context,tmp_path,monkeypatch):
    key,mandate,candle,journal=context
    app,window=workspace
    # The context fixture has a deterministic exact issued asset; override public catalog
    # for this isolated account fixture, without any real provider call.
    from stellarbot_app.wallet_operations import parse_asset
    pair=(parse_asset(mandate.base),parse_asset(mandate.quote))
    window.open_account(snapshot(key.public_key,"testnet"),
                        signing_session=SessionSigner(key,"testnet",key.public_key))
    window.offline=False
    bot=window.bot
    monkeypatch.setattr(bot,"_create_trading_pairs",lambda:[pair])
    window.open_research()
    research=window.research_window
    cutoff=int(time())//3600*3600
    path=tmp_path/"candles.json"
    path.write_bytes(data(mandate.quote.split(":")[1],cutoff))
    research.dataset_path.setText(str(path))
    research.cutoff.setDateTime(QDateTime.fromSecsSinceEpoch(cutoff,QTimeZone.utc()))
    research.strategy_kind.setCurrentIndex(research.strategy_kind.findData("sma_cross"))
    research.strategy_name.setText("My crossover")
    research.rule_fields["fast"].setValue(2)
    research.rule_fields["slow"].setValue(4)
    research.save_strategy_button.click()
    prefs=WorkspacePreferences.from_controller(window)
    assert len(prefs.get("strategy_library"))==1
    research.run_button.click()
    pump(app,lambda:not research._busy)
    assert research.report and research.assign_button.isEnabled()
    assert research.report["simulated_fill_count"]==1
    research.assign_button.click()
    assignment=prefs.get("strategy_assignment")
    assert assignment and assignment["pair"]==[mandate.base,mandate.quote]
    assert WorkspacePreferences("mainnet",key.public_key).get("strategy_assignment") is None
    assert not bot.running and bot.automation is None
    dialog=BotMandateDialog(window)
    assert dialog.market.count()==1 and dialog.strategy.revision==assignment["revision"]
    assert dialog.market.currentData()==pair
    # Editing the research inputs invalidates displayed proof, not a saved immutable assignment.
    research.rule_fields["fast"].setValue(3)
    assert research.report is None and not research.assign_button.isEnabled()
    assert dialog.strategy.fast==2
    with pytest.raises(WalletOperationError,match="differs"):
        window.start_automated_bot(replace(mandate,strategy=replace(dialog.strategy,fast=3)))
    # Explicitly authorize through the real dialog. All provider submissions are mocked.
    bars=pd.DataFrame([{"open_time":candle-(47-i)*3600,"close":float(price),
                       "close_exact":price,"MACD":0,"Signal":0,"RSI":50}
                       for i,price in enumerate(["1"]*47+["2"])])
    monkeypatch.setattr(bot,"_fetch_ohlcv",lambda *a:bars)
    monkeypatch.setattr(bot,"_apply_indicators",lambda *a:None)
    monkeypatch.setattr(bot,"_generate_signal",lambda *a:pytest.fail("Legacy strategy used"))
    monkeypatch.setattr(bot,"refresh_public_records",lambda:None)
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.PendingOperationJournal",lambda:journal)
    monkeypatch.setattr(botx,"verify_local_submission",lambda *a:None)
    posts=[]
    monkeypatch.setattr(botx,"submit_signed",lambda p,s:posts.append((p,s)))
    def observed(network,account,digest,expires):
        now=datetime.now(timezone.utc).isoformat()
        return ExecutionEvidence(network,account,digest,expires,"CONFIRMED",now,42,now,1,100)
    monkeypatch.setattr(botx,"observe_execution",observed)
    dialog.quote_cap.setText("3")
    dialog.slippage.setValue(75)
    dialog.start()
    pump(app,lambda:bot.thread is not None and not bot.thread.is_alive())
    assert len(posts)==1 and len(bot.trade_history)==1
    assert bot.trade_history.iloc[0]["result"]=="CONFIRMED"
    assert not bot.running and bot.automation is None and not bot.keypair.can_sign()
    assert prefs.get("strategy_assignment")==assignment
    window.offline=True
    research.close()


def test_invalid_assignment_and_expired_authorization_fail_closed(workspace,context,monkeypatch):
    key,mandate,candle,_=context
    app,window=workspace
    window.open_account(snapshot(key.public_key,"testnet"),
                        signing_session=SessionSigner(key,"testnet",key.public_key))
    window.offline=False
    spec=StrategySpec("Cross","sma_cross",fast=2,slow=4)
    cutoff=int(time())//3600*3600
    report=run_research(data(mandate.quote.split(":")[1],cutoff),cutoff,strategy=spec)
    assignment=assignment_from_report(report,"testnet")
    prefs=WorkspacePreferences.from_controller(window)
    assert not prefs.set("strategy_assignment",dict(assignment,revision="0"*64))
    assert prefs.set("strategy_assignment",assignment)
    with pytest.raises(WalletOperationError,match="differs"):
        window.start_automated_bot(mandate)
    with pytest.raises(WalletOperationError,match="expired"):
        replace(mandate,strategy=spec,expires=int(time())-1).validate()
    from stellarbot_app.wallet_operations import parse_asset
    pair=(parse_asset(mandate.base),parse_asset(mandate.quote))
    monkeypatch.setattr(window.bot,"_create_trading_pairs",lambda:[pair])
    dialog=BotMandateDialog(window)
    assert prefs.set("strategy_assignment",None)
    dialog.start()
    assert "changed" in dialog.notice.text()
    assert not window.bot.running and window.bot.automation is None
    dialog.reject()
    window.offline=True
