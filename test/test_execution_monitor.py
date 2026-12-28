from dataclasses import replace
from datetime import datetime, timezone
import json
from time import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from stellar_sdk import Keypair
from stellarbot_app.execution_monitor import (
    ExecutionEvidence, observe_execution, restore_evidence,
)
from stellarbot_app.wallet_operations import PASSPHRASES, WalletOperationError, TIMEOUT
from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
from src.modules.frames.execution_monitor_dialog import ExecutionMonitorDialog


ACCOUNT=Keypair.from_raw_ed25519_public_key(bytes([4])*32).public_key
OTHER=Keypair.from_raw_ed25519_public_key(bytes([5])*32).public_key
DIGEST="a"*64
NOW=int(time())
EXP=NOW+120
KEY=("testnet",ACCOUNT)


class Response:
    def __init__(self,data,status=200):
        self.data,self.status_code=data,status
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def iter_content(self,_size):yield json.dumps(self.data).encode()


def tx(**changes):
    return dict({"hash":DIGEST,"source_account":ACCOUNT,"successful":True,
                 "ledger":181,"created_at":datetime.fromtimestamp(NOW-5,timezone.utc).isoformat(),
                 "operation_count":1,"fee_charged":"100"},**changes)


def provider(record=None, status=200, *, network="testnet", bounds=None):
    calls=[]
    def get(url,**kw):
        calls.append(url)
        if url.endswith("/"):
            return Response({"network_passphrase":PASSPHRASES[network]})
        if "/transactions/" in url:
            return Response(record or {},status)
        if url.endswith("/ledgers") and bounds is not None:
            edge=bounds[0 if kw["params"]["order"]=="asc" else 1]
            return Response({"_embedded":{"records":[{"closed_at":datetime.fromtimestamp(edge,timezone.utc).isoformat()}]}})
        pytest.fail("Unexpected provider request")
    return get,calls


def evidence(**changes):
    get,_=provider(tx(**changes))
    return observe_execution(*KEY,DIGEST,EXP,getter=get,now=NOW)


def test_observation_requires_exact_account_network_and_ledger():
    r=evidence()
    assert r.state=="CONFIRMED" and r.ledger==181
    assert r.operation_count==1 and r.fee_stroops==100
    assert "Offer fills" in r.detail
    assert restore_evidence(r.public_record(),KEY)==r
    assert evidence(successful=False).state=="FAILED_ON_LEDGER"
    for changes in ({"hash":"b"*64},{"source_account":OTHER},{"ledger":0},
                    {"successful":1},{"created_at":datetime.fromtimestamp(EXP+60,timezone.utc).isoformat()}):
        assert evidence(**changes).state not in ("CONFIRMED","FAILED_ON_LEDGER")
    wrong,calls=provider(tx(),network="mainnet")
    assert observe_execution(*KEY,DIGEST,EXP,getter=wrong,now=NOW).state=="UNCONFIRMED"
    assert len(calls)==1


@pytest.mark.parametrize("status,state",[(404,"AWAITING_LEDGER"),(429,"UNAVAILABLE"),(500,"UNAVAILABLE")])
def test_not_found_or_provider_failure_is_not_terminal(status,state):
    get,calls=provider(status=status)
    result=observe_execution(*KEY,DIGEST,EXP,getter=get,now=NOW)
    assert result.state==state and not result.terminal
    assert len(calls)==2


def test_expired_requires_retained_ledger_evidence():
    expires=NOW-30
    get,_=provider(status=404,bounds=(expires-TIMEOUT-5,expires+5))
    assert observe_execution(*KEY,DIGEST,expires,getter=get,now=NOW).state=="EXPIRED_NOT_FOUND"
    get,_=provider(status=404,bounds=(expires-100,expires+5))
    assert observe_execution(*KEY,DIGEST,expires,getter=get,now=NOW).state=="UNCONFIRMED"


@pytest.mark.parametrize("late_status", [200, 429, 500])
def test_expiry_rechecks_hash_after_latest_ledger_and_preserves_journal(late_status,tmp_path):
    expires=NOW-30
    get,calls=provider(status=404,bounds=(expires-TIMEOUT-5,expires+5))
    lookups=0
    def racing_get(url,**kw):
        nonlocal lookups
        original=get(url,**kw)
        if "/transactions/" in url:
            lookups+=1
            if lookups>=3:
                # Horizon catches up after the earliest observations. The
                # eligible transaction can now appear, or lookup can fail.
                return Response(tx(created_at=datetime.fromtimestamp(expires-1,timezone.utc).isoformat()),
                                late_status)
        return original
    path=str(tmp_path/"racing.ini")
    journal=PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    journal[KEY]=(DIGEST,expires)
    journal.mark_intent(KEY,"SUBMISSION_REQUESTED","buy")
    result=observe_execution(*KEY,DIGEST,expires,getter=racing_get,now=NOW)
    assert result.state=="UNCONFIRMED" and not result.terminal
    assert lookups==3 and calls[-2].endswith("/ledgers") and calls[-1].endswith(DIGEST)
    journal.record_observation(KEY,result)
    reopened=PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    assert reopened[KEY]==(DIGEST,expires)
    with pytest.raises(WalletOperationError):
        reopened[KEY]=("b"*64,EXP)
    if late_status==200:
        confirmed=observe_execution(*KEY,DIGEST,expires,getter=racing_get,now=NOW)
        assert confirmed.state=="CONFIRMED"
        reopened.record_observation(KEY,confirmed)
        assert KEY not in reopened


def test_expiry_rejects_timezone_naive_ledger_evidence():
    expires=NOW-30
    get,_=provider(status=404,bounds=(expires-TIMEOUT-5,expires+5))
    def naive_get(url,**kw):
        response=get(url,**kw)
        if url.endswith("/ledgers"):
            response.data["_embedded"]["records"][0]["closed_at"]=response.data["_embedded"]["records"][0]["closed_at"].split("+")[0]
        return response
    assert observe_execution(*KEY,DIGEST,expires,getter=naive_get,now=NOW).state=="UNCONFIRMED"


def test_journal_terminal_persisted_before_clear_and_no_replay(tmp_path):
    path=str(tmp_path/"ops.ini")
    journal=PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    journal[KEY]=(DIGEST,EXP)
    journal.mark_intent(KEY,"EXPORTED_UNSIGNED","buy")
    get,_=provider(status=404)
    pending=observe_execution(*KEY,DIGEST,EXP,getter=get,now=NOW)
    journal.record_observation(KEY,pending)
    assert KEY in journal
    assert journal.intent(KEY)=="EXPORTED_UNSIGNED"
    journal.mark_intent(KEY,"SUBMISSION_REQUESTED","buy")
    journal.mark_intent(KEY,"CHECK_ONLY","buy")
    assert journal.intent(KEY)=="SUBMISSION_REQUESTED"
    complete=evidence()
    journal.record_observation(KEY,complete)
    reboot=PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    assert KEY not in reboot
    assert reboot.history(KEY)==[complete]
    assert reboot.intent_for(KEY,DIGEST)=={"intent":"SUBMISSION_REQUESTED","kind":"buy"}
    assert reboot.history(("mainnet",ACCOUNT))==[]
    assert reboot.history(("testnet",OTHER))==[]
    with pytest.raises(WalletOperationError):
        reboot[KEY]=(DIGEST,EXP)
    raw=(tmp_path/"ops.ini").read_text()
    assert "signed_xdr" not in raw and "private" not in raw


def test_wrong_hash_or_scope_cannot_release_pending(tmp_path):
    journal=PendingOperationJournal(QSettings(str(tmp_path/"ops.ini"),QSettings.IniFormat))
    journal[KEY]=(DIGEST,EXP)
    for invalid in (replace(evidence(),tx_hash="b"*64),replace(evidence(),account=OTHER),
                    replace(evidence(),ledger=None)):
        with pytest.raises(WalletOperationError):
            journal.record_observation(KEY,invalid)
        assert KEY in journal


def test_execution_monitor_polls_only_pending_account_and_ends_on_confirmation(tmp_path,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=QApplication.instance() or QApplication([])
    journal=PendingOperationJournal(QSettings(str(tmp_path/"ops.ini"),QSettings.IniFormat))
    journal[KEY]=(DIGEST,EXP)
    journal.mark_intent(KEY,"EXPORTED_UNSIGNED","sell")
    refresh=[]
    bot=SimpleNamespace(refresh_public_records=lambda:refresh.append(True))
    controller=SimpleNamespace(network=KEY[0],account_id=ACCOUNT,bot=bot,offline=False)
    # Defer the actual read to synthetic observation; no external request.
    observed=[]
    def reader(*args):
        observed.append(args)
        return evidence()
    dialog=ExecutionMonitorDialog(None,controller,journal=journal,reader=reader)
    import time as clock
    deadline=clock.monotonic()+5
    while KEY in journal and clock.monotonic()<deadline:
        app.processEvents()
        clock.sleep(.01)
    assert KEY not in journal
    assert observed==[(*KEY,DIGEST,EXP)]
    assert refresh==[True]
    assert not dialog.running and not dialog.timer.isActive()
    assert "CONFIRMED" in dialog.current.text()
    assert dialog.table.rowCount()==1
    dialog.reject()


def test_execution_monitor_ignores_session_change(tmp_path,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=QApplication.instance() or QApplication([])
    journal=PendingOperationJournal(QSettings(str(tmp_path/"ops.ini"),QSettings.IniFormat))
    journal[KEY]=(DIGEST,EXP)
    controller=SimpleNamespace(network=KEY[0],account_id=ACCOUNT,bot=object(),offline=True)
    dialog=ExecutionMonitorDialog(None,controller,journal=journal,reader=lambda *a:pytest.fail("offline request"))
    controller.network="mainnet"
    dialog._complete(evidence(),"")
    assert KEY in journal
    assert journal.history(KEY)==[]
    dialog.reject()


def test_cross_instance_write_lock_fails_closed(tmp_path):
    from PySide6.QtCore import QLockFile
    path=str(tmp_path/"ops.ini")
    journal=PendingOperationJournal(QSettings(path,QSettings.IniFormat))
    external=QLockFile(str(journal._lock_path()))
    assert external.tryLock(0)
    try:
        with pytest.raises(WalletOperationError,match="busy"):
            journal[KEY]=(DIGEST,EXP)
        assert KEY not in journal
    finally:
        external.unlock()
    journal[KEY]=(DIGEST,EXP)
    assert KEY in journal
