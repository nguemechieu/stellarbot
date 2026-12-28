"""Keep desktop preference/credential tests isolated from the actual user device."""
import pytest
from PySide6.QtCore import QSettings
from stellarbot_app.workspace_preferences import WorkspacePreferences
from src.modules.engine.credential_vault import CredentialVault, VaultError


@pytest.fixture(autouse=True)
def isolated_preferences_and_credentials(monkeypatch,tmp_path):
    path=str(tmp_path/"workspace-ui.ini")
    monkeypatch.setattr(WorkspacePreferences,"SETTINGS_FACTORY",staticmethod(
        lambda:QSettings(path,QSettings.IniFormat)))
    def no_device_vault():
        raise VaultError("Device credential vault is disabled in tests.")
    monkeypatch.setattr(CredentialVault,"_backend",staticmethod(no_device_vault))
