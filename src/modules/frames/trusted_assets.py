"""Compatibility entry point for the original trusted-assets frame."""
from src.modules.frames.assets_frame import AssetsFrame


class TrustedAsset(AssetsFrame):
    def create_trusted_line(self):
        self._add_trustline()

    def get_trusted_assets(self):
        observation=self.bot.records.get("balances")
        return list(observation.rows) if observation.state=="ready" else []
