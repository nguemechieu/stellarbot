import hashlib
import json

import pytest
from stellarbot_app.dataset_manager import save_bundle
from stellarbot_app.market_data import CoverageResult, MarketDataError


def test_bundle_preserves_bytes_and_receipt_and_refuses_overwrites(tmp_path):
    from stellarbot_app.dataset_manager import USDC_ISSUER
    base={"code":"XLM","issuer":None}
    quote={"code":"USDC","issuer":USDC_ISSUER}
    raw=json.dumps({"network":"mainnet","base":base,"quote":quote,"interval_seconds":60,"source":"synthetic regression only","candles":[{"open_time":i*60,"open":"1","high":"1","low":"1","close":"1","volume":"1"} for i in range(1,36)]}).encode()
    receipt = {"status":"coverage_validated","dataset_sha256":hashlib.sha256(raw).hexdigest(),"network":"mainnet","base":base,"quote":quote,"interval_seconds":60,"start":60,"end_exclusive":2160,"dataset_candle_count":35,"missing_count":0}
    path, proof = save_bundle(tmp_path/"dataset.json", CoverageResult(raw,receipt))
    assert path.read_bytes() == raw
    assert json.loads(proof.read_text()) == receipt
    with pytest.raises(MarketDataError):
        save_bundle(path,CoverageResult(raw,receipt))
    assert path.read_bytes() == raw


def test_unverified_result_not_written(tmp_path):
    path = tmp_path/"dataset.json"
    with pytest.raises(MarketDataError):
        save_bundle(path,CoverageResult(b"bad",{"status":"coverage_validated","dataset_sha256":"bad"}))
    assert not path.exists()
    assert not list(tmp_path.iterdir())


def test_dataset_dialog_defaults_to_mainnet_xlm_usdc(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from stellarbot_app.dataset_manager import DatasetManager
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=QApplication.instance() or QApplication([])
    dialog=DatasetManager()
    assert dialog.base.text()=="XLM"
    assert dialog.quote.text().startswith("USDC:")
    assert dialog.interval.currentData()==3600
    assert (dialog.end_date.dateTime().toSecsSinceEpoch()-dialog.start_date.dateTime().toSecsSinceEpoch())==48*3600
    dialog.close()
    app.processEvents()
