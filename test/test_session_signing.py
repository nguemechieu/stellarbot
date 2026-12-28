from dataclasses import replace
from time import time
from PySide6.QtWidgets import QMessageBox
from stellar_sdk import Account, Asset, Keypair, Network, TransactionBuilder, TransactionEnvelope
import pytest

from src.modules.engine.session_signing import SessionSigner, verify_local_submission, SESSION_SECONDS
from src.modules.frames.wallet_operation_dialog import WalletOperationDialog
from src.modules.frames.home import Home
from stellarbot_app.wallet_operations import PreparedOperation, WalletOperationError
from stellarbot_app.settings_manager import SettingsManager
from test_original_workspace import workspace, snapshot, pump, ISSUER


def operation(keypair, network="testnet", unsupported=False):
    expires=int(time())+300
    builder=TransactionBuilder(Account(keypair.public_key,1),
        Network.TESTNET_NETWORK_PASSPHRASE if network=="testnet" else Network.PUBLIC_NETWORK_PASSPHRASE,100)
    builder.add_time_bounds(0,expires)
    if unsupported:
        builder.append_set_options_op(master_weight=0)
    else:
        builder.append_change_trust_op(Asset("TEST",ISSUER))
    envelope=builder.build()
    return PreparedOperation(network,keypair.public_key,envelope.to_xdr(),envelope.hash_hex(),expires,"Fixture operation")


def test_session_signer_exact_scope_expiry_and_no_other_operations(monkeypatch):
    key=Keypair.random()
    clock=[100.]
    session=SessionSigner(key,"testnet",key.public_key,clock=lambda:clock[0])
    prepared=operation(key)
    raw=session.sign_reviewed(prepared,"trust")
    signed=TransactionEnvelope.from_xdr(raw,Network.TESTNET_NETWORK_PASSPHRASE)
    assert signed.hash_hex()==prepared.tx_hash and len(signed.signatures)==1
    key.verify(signed.hash(),signed.signatures[0].signature)
    for invalid,kind in ((replace(prepared,tx_hash="0"*64),"trust"),
                         (replace(prepared,account=ISSUER),"trust"),
                         (replace(prepared,xdr=raw),"trust"),
                         (replace(prepared,expires=int(time())-1),"trust"),
                         (operation(key,unsupported=True),"trust"),
                         (prepared,"buy")):
        with pytest.raises(WalletOperationError):
            session.sign_reviewed(invalid,kind)
    clock[0]+=SESSION_SECONDS
    assert session.remaining()==0
    with pytest.raises(WalletOperationError):
        session.sign_reviewed(prepared,"trust")
    main=SessionSigner(key,"mainnet",key.public_key)
    monkeypatch.delenv("STELLARBOT_ENABLE_MAINNET_WALLET_OPERATIONS",raising=False)
    with pytest.raises(WalletOperationError,match="opt-in"):
        main.sign_reviewed(operation(key,"mainnet"),"trust")
    main.revoke()
    assert not main.permits("mainnet",key.public_key)


def test_preflight_rechecks_sequence_and_master_signing_weight(monkeypatch):
    key=Keypair.random()
    prepared=operation(key)
    row={"sequence":"1","thresholds":{"med_threshold":1},
         "signers":[{"key":key.public_key,"type":"ed25519_public_key","weight":1}]}
    monkeypatch.setattr("src.modules.engine.session_signing._context",lambda *args:(row,1,100))
    verify_local_submission(prepared)
    row["sequence"]="2"
    with pytest.raises(WalletOperationError,match="sequence"):
        verify_local_submission(prepared)
    row["sequence"]="1"
    row["thresholds"]["med_threshold"]=2
    with pytest.raises(WalletOperationError,match="additional"):
        verify_local_submission(prepared)


def test_login_sign_once_revocation_and_confirmation(workspace,monkeypatch,tmp_path):
    from PySide6.QtCore import QSettings
    from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
    app,window=workspace
    key=Keypair.random()
    login=window.current_frame
    login.account_id_entry.setText(key.public_key)
    login.secret_key_entry.setText(key.secret)
    login.signing_opt_in.setChecked(True)
    login.remember_me.setChecked(True)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    session=window.signing_session
    assert session is not None and session.remaining()>0
    assert not window.bot.keypair.can_sign()
    assert key.secret not in SettingsManager.SETTINGS_FILE.read_text()
    window.offline=False
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.PendingOperationJournal",
                        lambda:PendingOperationJournal(QSettings(str(tmp_path/"journal.ini"),QSettings.IniFormat)))
    dialog=WalletOperationDialog(window,window,"trust")
    dialog.prepared=operation(key)
    dialog._busy(False)
    assert dialog.local_submit.isEnabled()
    # No third-party request or broadcast: intercept the final dispatch boundary.
    calls=[]
    monkeypatch.setattr(dialog,"_start_submission",lambda signed,signer=None:calls.append((signed,signer)))
    monkeypatch.setattr(dialog,"_confirm",lambda local=False:False)
    dialog._submit_local()
    assert not calls
    monkeypatch.setattr(dialog,"_confirm",lambda local=False:True)
    dialog._submit_local()
    assert len(calls)==1 and calls[0][1] is session
    assert TransactionEnvelope.from_xdr(calls[0][0],Network.TESTNET_NETWORK_PASSPHRASE).hash_hex()==dialog.prepared.tx_hash
    window.revoke_signing()
    dialog._update_local_signing()
    assert not dialog.local_submit.isEnabled() and not session.remaining()
    dialog._submit_local()
    assert len(calls)==1
    dialog.close()
    window.offline=True
    window.logout()
    assert window.signing_session is None

@pytest.mark.parametrize("revoke_during_preflight",[False,True])
def test_local_dispatch_rechecks_session_and_journals_once(workspace,monkeypatch,tmp_path,revoke_during_preflight):
    from PySide6.QtCore import QSettings
    from src.modules.frames.wallet_operation_dialog import PendingOperationJournal
    app,window=workspace
    key=Keypair.random()
    signer=SessionSigner(key,"testnet",key.public_key)
    window.open_account(snapshot(key.public_key,"testnet"),signing_session=signer)
    window.offline=False
    journal=PendingOperationJournal(QSettings(str(tmp_path/"pending.ini"),QSettings.IniFormat))
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.PendingOperationJournal",lambda:journal)
    dialog=WalletOperationDialog(window,window,"trust")
    dialog.prepared=operation(key)
    dialog._busy(False)
    calls=[]
    def preflight(p):
        assert p==dialog.prepared
        if revoke_during_preflight:
            signer.revoke()
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.verify_local_submission",preflight)
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.submit_signed",lambda *a:calls.append(a))
    monkeypatch.setattr("src.modules.frames.wallet_operation_dialog.observe_execution",lambda *a:None)
    monkeypatch.setattr(dialog,"_confirm",lambda local=False:True)
    dialog._submit_local()
    pump(app,lambda:not dialog.busy)
    assert len(calls)==(0 if revoke_during_preflight else 1)
    assert journal[dialog.key]==(dialog.prepared.tx_hash,dialog.prepared.expires)
    assert journal.intent(dialog.key)=="SUBMISSION_REQUESTED"
    dialog._submit_local()
    assert len(calls)==(0 if revoke_during_preflight else 1)
    dialog.close()
    window.offline=True
