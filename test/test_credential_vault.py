"""All credential tests use disposable synthetic keys and a fake vault, never the OS vault."""
import json
from types import SimpleNamespace
import pytest
from stellar_sdk import Keypair

from src.modules.engine.credential_vault import CredentialVault, VaultError
from src.modules.engine import credential_vault
from src.modules.engine.session_signing import SessionSigner, SESSION_SECONDS
from src.modules.frames.home import Home
from stellarbot_app.settings_manager import SettingsManager
from test_original_workspace import workspace,pump
from test_dex_orders import KEY,ACCOUNT

ORIGINAL_BACKEND=CredentialVault._backend


class VaultFixture:
    def __init__(self):
        self.values={}
        self.writes=[]
    def set_password(self,service,user,value):
        self.values[service,user]=value
        self.writes.append((service,user))
    def get_password(self,service,user):
        return self.values.get((service,user))
    def delete_password(self,service,user):
        if (service,user) not in self.values:
            raise KeyError
        del self.values[service,user]


def test_vault_exact_scope_and_mismatch_and_forget(monkeypatch):
    vault=VaultFixture()
    monkeypatch.setattr(CredentialVault,"_backend",staticmethod(lambda:vault))
    CredentialVault.save("mainnet",ACCOUNT,KEY.secret)
    assert CredentialVault.load("mainnet",ACCOUNT)==KEY.secret
    with pytest.raises(VaultError,match="No saved"):
        CredentialVault.load("testnet",ACCOUNT)
    with pytest.raises(VaultError,match="does not match"):
        CredentialVault.save("mainnet",ACCOUNT,Keypair.random().secret)
    with pytest.raises(VaultError,match="Choose a valid"):
        CredentialVault.load("wrong",ACCOUNT)
    assert len(vault.writes)==1
    CredentialVault.forget("mainnet",ACCOUNT)
    assert not vault.values


def test_no_generic_or_plaintext_backend(monkeypatch):
    monkeypatch.setattr(credential_vault.sys,"platform","linux")
    monkeypatch.setattr(credential_vault.importlib,"import_module",
        lambda name:SimpleNamespace(Keyring=type("PlaintextKeyring",(),{"priority":1})))
    calls=[]
    def untrusted_module(name):
        calls.append(name)
        return SimpleNamespace(Keyring=type("PlaintextKeyring",(),{"priority":1}))
    monkeypatch.setattr(credential_vault.importlib,"import_module",untrusted_module)
    with pytest.raises(VaultError,match="unavailable"):
        ORIGINAL_BACKEND()
    assert calls==["keyring.backends.SecretService"]


def test_opt_in_vault_signin_and_forget_without_persistent_seed(monkeypatch,workspace):
    app,window=workspace
    vault=VaultFixture()
    monkeypatch.setattr(CredentialVault,"_backend",staticmethod(lambda:vault))
    window.show_frame("Login")  # construct with supported fixture backend
    login=window.current_frame
    login.network.setCurrentText("mainnet")
    login.account_id_entry.setText(ACCOUNT)
    login.remember_me.setChecked(True)
    login.secret_key_entry.setText(KEY.secret)
    assert login.remember_secret.isEnabled() and not login.remember_secret.isChecked()
    login.remember_secret.setChecked(True)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    assert len(vault.writes)==1 and vault.values[("StellarBot/Wallet/mainnet",ACCOUNT)]==KEY.secret
    saved=SettingsManager.SETTINGS_FILE.read_text()
    assert KEY.secret not in saved and "network" in saved and "mainnet" in saved
    assert set(json.loads(saved))=={"account_id","remember_me","network"}
    assert window.signing_session.permits_manual_order("mainnet",ACCOUNT)
    window.logout()
    login=window.current_frame
    assert login.account_id_entry.text()==ACCOUNT and login.network.currentText()=="mainnet"
    assert not login.secret_key_entry.text() and not login.remember_secret.isChecked()
    assert window.signing_session is None
    login.saved_signin.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    assert window.signing_session.permits_manual_order("mainnet",ACCOUNT)
    assert len(vault.writes)==1
    window.logout()
    login=window.current_frame
    login.forget_secret.click()
    assert not vault.values and "removed" in login.info_label.text().lower()
    assert window.signing_session is None


def test_no_opt_in_or_failed_login_never_saves_secret(monkeypatch,workspace):
    app,window=workspace
    vault=VaultFixture()
    monkeypatch.setattr(CredentialVault,"_backend",staticmethod(lambda:vault))
    window.show_frame("Login")
    login=window.current_frame
    login.account_id_entry.setText(ACCOUNT)
    login.secret_key_entry.setText(KEY.secret)
    login.login_button.click()
    pump(app,lambda:isinstance(window.current_frame,Home))
    assert not vault.writes and window.signing_session is not None
    window.logout()
    login=window.current_frame
    login.account_id_entry.setText(ACCOUNT)
    login.secret_key_entry.setText(Keypair.random().secret)
    login.remember_secret.setChecked(True)
    login.login_button.click()
    assert not vault.writes and window.signing_session is None


def test_expired_signer_cannot_store_secret(monkeypatch):
    vault=VaultFixture()
    monkeypatch.setattr(CredentialVault,"_backend",staticmethod(lambda:vault))
    clock=[0.0]
    signer=SessionSigner(KEY,"testnet",ACCOUNT,clock=lambda:clock[0])
    clock[0]+=SESSION_SECONDS
    with pytest.raises(VaultError,match="expired"):
        signer.remember_secret_on_device()
    assert not vault.values
