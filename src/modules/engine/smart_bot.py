from __future__ import annotations
import logging, threading, time
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional, Callable
import pandas as pd
from stellar_sdk import Server, Asset, Keypair
from stellar_sdk.client.requests_client import RequestsClient
from urllib.parse import urlsplit
import requests
from stellarbot_app.public_account import HORIZON, fetch_account
from stellarbot_app.market_labels import pair_key, pair_labels
from stellarbot_app.research import strategy_signal
from src.modules.engine.workspace_records import WorkspaceRecords, embedded_records
from ta.momentum import RSIIndicator
from ta.trend import MACD


class PublicHorizonSession(requests.Session):
    """Allow bounded public reads only on the selected Horizon host."""
    def __init__(self, root):
        super().__init__()
        self.host = urlsplit(root).netloc

    def request(self, method, url, **kwargs):
        parsed = urlsplit(url)
        if method.upper() != "GET" or parsed.scheme != "https" or parsed.netloc != self.host:
            raise RuntimeError("Only public reads on the selected network are permitted.")
        kwargs["allow_redirects"] = False
        return super().request(method, url, **kwargs)


class PublicHorizonClient(RequestsClient):
    def __init__(self, root):
        super().__init__(num_retries=0, request_timeout=5, session=PublicHorizonSession(root))

    def get(self, url, params=None, max_content_size=None):
        return super().get(url, params, min(max_content_size or 2**21, 2**21))

    def post(self, *args, **kwargs):
        raise RuntimeError("Financial submission is not authorized.")


# ===============================================================
# EVENT SYSTEM
# ===============================================================
class EventListener:
    """Lightweight publish/subscribe system for asynchronous updates."""
    def __init__(self):
        self._subs: Dict[str, List[Callable]] = {}

    def subscribe(self, name: str, fn: Callable):
        self._subs.setdefault(name, []).append(fn)

    def notify(self, name: str, data=None):
        for fn in self._subs.get(name, []):
            try:
                fn(name, data)
            except Exception as e:
                print(f"[Event Error] {fn}: {e}")


# ===============================================================
# SMARTBOT CORE
# ===============================================================
class SmartBot:
    """💡 Advanced Stellar Trading Bot — stable, threaded, and UI-ready."""

    def __init__(self, controller, *, snapshot=None, server=None):
        self.controller = controller
        self.logger = self._setup_logger()
        self.running = False
        self.test_mode = True
        self.automation = None
        self.research_assignment = None
        self.interval_seconds = 60
        self.resolution = 3600000  # 1h

        # --- Stellar Setup ---
        self.network = controller.network
        self.account_id = controller.account_id
        root = HORIZON[self.network]
        self.server = server or Server(root, client=PublicHorizonClient(root))
        self.keypair = Keypair.from_public_key(self.account_id)
        self.account = None
        self._stop_event = threading.Event()
        self._refresh_thread = None
        self._session_closed = threading.Event()
        self.records = WorkspaceRecords()
        self.latest_signals = {}
        self.snapshot = None

        # --- Default pair ---
        self.selling = Asset.native()
        self.buying = None

        # --- State & Lock ---
        self._lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None

        # --- DataFrames ---
        self.assets_df = pd.DataFrame()
        self.accounts_df = pd.DataFrame()
        self.transactions_df = pd.DataFrame()
        self.effects_df = pd.DataFrame()
        self.offers_df = pd.DataFrame()
        self.orderbook_df = pd.DataFrame()
        self.payments_df = pd.DataFrame()
        self.trades_df = pd.DataFrame()
        self.fees_stats_df = pd.DataFrame()
        self.operations_df = pd.DataFrame()
        self.ledger_df = pd.DataFrame()
        self.trade_history = pd.DataFrame(columns=[
            "pair", "side", "amount", "price", "hash", "result", "timestamp"
        ])

        # --- Events ---
        self.events = EventListener()
        self.events.subscribe("market_update", self._on_market_update)

        # --- Initialization ---
        if snapshot is not None:
            self._set_snapshot(snapshot)
        self.logger.info("✅ SmartBot initialized successfully.")

    # ===============================================================
    # LOGGER
    # ===============================================================
    def _setup_logger(self):
        logger = logging.getLogger("SmartBot")
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        return logger

    # ===============================================================
    # ACCOUNT INIT
    # ===============================================================
    def _set_snapshot(self, snapshot):
        if snapshot.account_id != self.account_id or snapshot.network != self.network:
            raise RuntimeError("Account context mismatch.")
        self.snapshot = snapshot
        balances = []
        self.buying = None
        for b in snapshot.balances:
            row = {"asset_type": b.kind, "balance": str(b.amount)}
            if b.kind.startswith("credit_"):
                row.update(asset_code=b.code, asset_issuer=b.issuer, is_authorized=b.authorized)
                if self.buying is None and b.authorized:
                    self.buying = Asset(b.code, b.issuer)
            elif b.kind == "liquidity_pool_shares":
                row["liquidity_pool_id"] = b.issuer
            for name in ("limit", "buying_liabilities", "selling_liabilities"):
                value = getattr(b, name, None)
                if value is not None:
                    row[name] = str(value)
            balances.append(row)
        self.accounts_df = pd.DataFrame([{"account_id": snapshot.account_id,
                                         "balances": balances,
                                         "last_modified_ledger": snapshot.ledger}])
        self.assets_df = pd.DataFrame(balances)
        self.records.ready("balances", balances)

    def refresh_public_records(self):
        if self._session_closed.is_set() or (self._refresh_thread and self._refresh_thread.is_alive()):
            return
        self._refresh_thread = threading.Thread(target=self._initialize_account, daemon=True)
        self._refresh_thread.start()

    def close_session(self):
        self._session_closed.set()
        self.stop()

    def _initialize_account(self):
        # Each observation has independent availability. A failed provider read
        # cannot turn a stale account balance or failed history into zero.
        self.records.loading("balances")
        try:
            snapshot = self.controller.fetch_account(self.account_id, self.network)
            if not self._session_closed.is_set():
                self._set_snapshot(snapshot)
        except Exception:
            self.records.unavailable("balances")
        readers = (
            ("transactions", lambda: self.server.transactions().for_account(self.account_id).order(desc=True).limit(50).call(), 50),
            ("effects", lambda: self.server.effects().for_account(self.account_id).order(desc=True).limit(50).call(), 50),
            ("offers", lambda: self.server.offers().for_account(self.account_id).limit(50).call(), 50),
            ("payments", lambda: self.server.payments().for_account(self.account_id).order(desc=True).limit(50).call(), 50),
            ("trades", lambda: self.server.trades().for_account(self.account_id).order(desc=True).limit(50).call(), 50),
            ("ledger", lambda: self.server.ledgers().order(desc=True).limit(25).call(), 25),
            ("market_assets", lambda: self.server.assets().order(desc=True).limit(100).call(), 100),
        )
        for name, reader, limit in readers:
            if self._session_closed.is_set():
                return
            self.records.loading(name)
            try:
                rows = embedded_records(reader(), limit)
                if self._session_closed.is_set():
                    return
                self.records.ready(name, rows)
                df = pd.DataFrame([{"_embedded":{"records":rows}}]) if name in {"payments", "transactions"} else pd.DataFrame(rows)
                attr = name + "_df"
                if name != "market_assets":
                    setattr(self, attr, df)
            except Exception:
                self.records.unavailable(name)
        # Pool IDs are taken only from the verified connected account.
        if self._session_closed.is_set():
            return
        self.records.loading("liquidity")
        try:
            obs = self.records.get("balances")
            if obs.state != "ready":
                raise ValueError("Account unavailable")
            pools = []
            pool_rows = [r for r in obs.rows if r.get("asset_type") == "liquidity_pool_shares"]
            if len(pool_rows) > 20:
                raise ValueError("Too many liquidity pools for bounded refresh")
            for row in pool_rows:
                if self._session_closed.is_set():
                    return
                pool_id = row["liquidity_pool_id"]
                pool = self.server.liquidity_pools().liquidity_pool(pool_id).call()
                if not isinstance(pool, dict) or pool.get("id") != pool_id:
                    raise ValueError("Liquidity pool identity mismatch")
                pools.append(dict(pool, my_shares=row["balance"]))
            self.records.ready("liquidity", pools)
        except Exception:
            self.records.unavailable("liquidity")

    # ===============================================================
    # START/STOP
    # ===============================================================
    def start(self, assignment=None):
        self._start(None, assignment)

    def start_automation(self, executor):
        # Entry point requires an explicitly scoped executor; never auto-upgrade
        # a research run into a live run.
        self._start(executor)

    def _start(self, executor, assignment=None):
        with self._lock:
            if self._session_closed.is_set():
                raise RuntimeError("Account session closed.")
            if self.running or (self.thread and self.thread.is_alive()):
                return
            if self.buying is None:
                raise RuntimeError("No issuer-qualified credit asset is available.")
            self._stop_event.clear()
            if executor is not None and not executor.active():
                raise RuntimeError("No current automated trading authorization.")
            self.automation=executor
            self.research_assignment=assignment
            self.test_mode=executor is None
            self.running = True
            self._status("RUNNING", "Research only — no orders will be placed" if executor is None else
                         "Authorized bot · bounded direct conversions · no resting orders")
            self.thread = threading.Thread(target=self._run_loop, daemon=True)
            self.thread.start()

    def stop(self):
        self._stop_event.set()
        self.running = False
        self._status("STOPPED", "Bot stopped; no new automated transactions" if self.automation else
                     "Research stopped; no signing authority")

    def _status(self, status, message):
        if getattr(self.controller, "bot", None) is self:
            self.controller.server_msg.update(status=status, message=message)

    # ===============================================================
    # MAIN LOOP
    # ===============================================================
    def _run_loop(self):
        """Run original MACD/RSI signals; only an explicit live mandate may execute."""
        executor=self.automation
        assignment=self.research_assignment
        final_status, final_message="STOPPED","Research stopped; no orders submitted"
        if executor is not None:
            final_message="Automated bot stopped; inspect transaction history if any operation was submitted."
        try:
            while not self._stop_event.is_set():
                if executor is not None:
                    if not executor.active():
                        final_message="Automation expired, stopped, or its risk budget was exhausted."
                        break
                    from stellarbot_app.wallet_operations import parse_asset
                    pairs=[(parse_asset(executor.mandate.base),parse_asset(executor.mandate.quote))]
                elif assignment:
                    from stellarbot_app.wallet_operations import parse_asset
                    pairs=[tuple(parse_asset(token) for token in assignment["pair"])]
                else:
                    pairs = self._create_trading_pairs()
                labels = pair_labels(pairs)
                if len(pairs)>20:
                    self._status("DEGRADED", "Research scan capped at 20 account markets per cycle")
                for base, quote in pairs[:20]:
                    if self._stop_event.is_set():
                        break
                    df = self._fetch_ohlcv(base, quote)
                    if df is None or len(df) < 35:
                        self._status("DEGRADED", "Insufficient completed research candles")
                        continue
                    self._apply_indicators(df)
                    from stellarbot_app.market_watchlist import pair_text
                    pair = "/".join(pair_text((base,quote)))
                    market_label = labels[pair_key((base, quote))]
                    from stellarbot_app.research import validate_assignment
                    spec = getattr(executor.mandate, "strategy", None) if executor else (
                        validate_assignment(assignment) if assignment else None)
                    if spec is None:
                        signal = self._generate_signal(df, pair)
                    else:
                        # A mandate pins the immutable strategy, independent of later workspace edits.
                        cutoff = int(time.time()) // 3600 * 3600
                        recent = df.tail(48)
                        stamps = recent["open_time"].tolist()
                        if stamps != list(range(cutoff-48*3600, cutoff, 3600)):
                            self._status("DEGRADED", "Assigned strategy needs 48 fresh completed hourly candles")
                            continue
                        closes = recent["close_exact"] if "close_exact" in recent else recent["close"]
                        side = strategy_signal(spec, closes.tolist())
                        signal = {"pair": pair, "side": side, "price": closes.iloc[-1]} if side else None
                    if not self._stop_event.is_set():
                        with self._lock:
                            self.latest_signals[pair] = {"market": pair, "market_label": market_label, "price": str(df.iloc[-1]["close"]), "rsi": str(df.iloc[-1]["RSI"]), "macd": str(df.iloc[-1]["MACD"]), "signal": signal["side"] if signal else "HOLD", "strategy": spec.name if spec else "Legacy MACD/RSI", "observed_at": datetime.now().astimezone().isoformat()}
                            observations = list(self.latest_signals.values())
                        self.records.ready("analysis", observations)
                        self._status("RUNNING", f"{'Bot' if executor else 'Research'} signal: {signal['side'] if signal else 'HOLD'} · {market_label}")
                        if executor is not None and signal:
                            # Only the newest completed candle is authorized.
                            candle=int(df.iloc[-1]["open_time"])
                            prepared,state=executor.run(signal["side"],candle,signal["price"])
                            if prepared is not None:
                                self._record_trade(pair,signal["side"],executor.mandate.quantity,
                                    str(signal["price"]),prepared.tx_hash,state)
                                self.refresh_public_records()
                                self._status("RUNNING",f"Bot conversion {state} · {market_label}")
                    if executor is not None and not executor.active():
                        break
                if executor is not None and not executor.active():
                    final_message="Automation expired, stopped, or its risk budget was exhausted."
                    break
                self._stop_event.wait(self.interval_seconds)
        except Exception as exc:
            if executor is not None:
                from stellarbot_app.wallet_operations import WalletOperationError
                final_status="BLOCKED"
                final_message=str(exc) if isinstance(exc,WalletOperationError) else "Automated execution unavailable; review pending transaction status."
            else:
                final_message="Research stopped: data unavailable"
        finally:
            self.running = False
            self.automation=None
            self.research_assignment=None
            self.test_mode=True
            self._status(final_status, final_message)

    # ===============================================================
    # STRATEGY
    # ===============================================================
    def _generate_signal(self, df: pd.DataFrame, pair: str) -> Optional[dict]:
        """Generate trading signal using MACD + RSI."""
        last = df.iloc[-1]
        macd, signal, rsi = last.get("MACD"), last.get("Signal"), last.get("RSI")
        if pd.isna(macd) or pd.isna(signal) or pd.isna(rsi):
            return None

        if macd > signal and rsi < 30:
            return {"pair": pair, "side": "BUY", "amount": 10, "price": last["close"]}
        elif macd < signal and rsi > 70:
            return {"pair": pair, "side": "SELL", "amount": 10, "price": last["close"]}
        return None

    # ===============================================================
    # MARKET DATA
    # ===============================================================
    def _fetch_ohlcv(self, base: Asset, quote: Asset, start_time=None, end_time=None) -> Optional[pd.DataFrame]:
        from stellarbot_app.market_data import acquire_history
        try:
            cutoff = int(time.time()) // 3600 * 3600
            evidence = acquire_history(self.network,
                {"code": base.code, "issuer": base.issuer},
                {"code": quote.code, "issuer": quote.issuer},
                3600, cutoff - 48 * 3600, cutoff, cancelled=self._stop_event.is_set)
            if evidence.dataset is None:
                return None
            import json
            rows = json.loads(evidence.dataset)["candles"]
            df = pd.DataFrame(rows)
            df["close_exact"] = df["close"]
            df["close"] = pd.to_numeric(df["close"])
            return df
        except Exception:
            self.logger.warning("Historical research data unavailable")
            return None

    # ===============================================================
    # INDICATORS
    # ===============================================================
    def _apply_indicators(self, df: pd.DataFrame):
        try:
            df["RSI"] = RSIIndicator(df["close"], window=14).rsi()
            macd = MACD(df["close"])
            df["MACD"], df["Signal"] = macd.macd(), macd.macd_signal()
        except Exception as e:
            self.logger.warning(f"Indicator error: {e}")

    # ===============================================================
    # EXECUTION
    # ===============================================================
    def execute_trade(self, signal: dict):
        """Legacy strategy output is research evidence only, never an order."""
        raise RuntimeError("Trading is disabled pending signing and reconciliation verification.")

    def _record_trade(self, pair, side, amount, price, tx_hash, result):
        with self._lock:
            entry = {"pair": pair, "side": side, "amount": amount, "price": price,
                     "hash": tx_hash, "result": result, "timestamp": datetime.now()}
            self.trade_history = pd.concat([self.trade_history, pd.DataFrame([entry])], ignore_index=True)

    # ===============================================================
    # BACKGROUND UPDATERS
    # ===============================================================
    def _start_background_updaters(self):
        """Start async loops to refresh all dataframes."""
        for fn in [self._update_transactions, self._update_effects, self._update_ledger]:
            threading.Thread(target=fn, daemon=True).start()

    def _update_transactions(self):
        while self.running:
            try:
                res = self.server.transactions().for_account(self.account_id).order(desc=True).limit(100).call()
                self.transactions_df = pd.DataFrame(res["_embedded"]["records"])
            except Exception as e:
                self.logger.warning(f"Transaction update failed: {e}")
            time.sleep(300)

    def _update_effects(self):
        while self.running:
            try:
                res = self.server.effects().for_account(self.account_id).order(desc=True).limit(100).call()
                self.effects_df = pd.DataFrame(res["_embedded"]["records"])
            except Exception as e:
                self.logger.warning(f"Effects update failed: {e}")
            time.sleep(600)

    def _update_ledger(self):
        while self.running:
            try:
                res = self.server.ledgers().order(desc=True).limit(50).call()
                self.ledger_df = pd.DataFrame(res["_embedded"]["records"])
            except Exception as e:
                self.logger.warning(f"Ledger update failed: {e}")
            time.sleep(900)

    # ===============================================================
    # HELPERS
    # ===============================================================
    def _create_trading_pairs(self):
        if self.accounts_df.empty:
            return []
        return [(Asset.native(), Asset(row["asset_code"], row["asset_issuer"]))
                for row in self.accounts_df.iloc[0]["balances"]
                if row["asset_type"].startswith("credit_") and row.get("is_authorized") is True]

    def _on_market_update(self, event, data):
        self._status("RUNNING", "Research market observation updated")

