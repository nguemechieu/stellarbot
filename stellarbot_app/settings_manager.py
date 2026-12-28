"""Persist only explicitly allowed, non-secret settings."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from stellarbot_app.public_account import valid_account


class SettingsManager:
    SETTINGS_FILE = Path.home() / ".stellarbot" / "user_settings.json"

    @classmethod
    def _safe_settings(cls, settings):
        if not isinstance(settings, dict):
            return {}
        account = settings.get("account_id", "")
        remember = settings.get("remember_me") is True and valid_account(account)
        result={"remember_me": remember, "account_id": account if remember else ""}
        network=settings.get("network")
        if network in ("mainnet","testnet"):
            result["network"]=network
        return result

    @classmethod
    def save_settings(cls, settings):
        path = Path(cls.SETTINGS_FILE)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                    delete=False) as file:
                temp = Path(file.name)
                json.dump(cls._safe_settings(settings), file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    @classmethod
    def load_settings(cls):
        try:
            content = json.loads(Path(cls.SETTINGS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return cls._safe_settings(content)
