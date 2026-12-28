"""Read-only exact-asset portfolio exposure over current Stellar observations."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from collections import defaultdict

from stellarbot_app.public_account import AccountSnapshot, HORIZON, valid_account
from stellarbot_app.market_watchlist import MAX_AGE_SECONDS, MAX_WATCH, exact_pair, scan_watchlist
from stellarbot_app.wallet_operations import (
    MAX_AMOUNT, WalletOperationError, asset, asset_text, parse_asset,
    _pool_observation, _withdraw_estimates, _decimal,
)


class PortfolioError(ValueError):
    """Safe, displayable error for invalid or unavailable portfolio evidence."""


@dataclass(frozen=True)
class ExposureRow:
    asset: str
    balance: Decimal
    pool_underlying: Decimal
    selling_liabilities: Decimal | None
    buying_liabilities: Decimal | None
    authorized: bool | None
    price_state: str
    rate: Decimal | None
    value: Decimal | None
    spread_bps: Decimal | None
    price_observed_at: datetime | None
    weight: Decimal | None


@dataclass(frozen=True)
class ExposureReport:
    network: str
    account: str
    quote: str
    account_ledger: int
    account_observed_at: datetime
    pool_observed_at: datetime | None
    market_ledger: int | None
    market_ledger_closed_at: datetime | None
    observed_at: datetime
    rows: tuple[ExposureRow, ...]
    unresolved_pools: tuple[tuple[str, str], ...]
    priced_subtotal: Decimal | None
    total_value: Decimal | None
    largest_weight: Decimal | None
    concentration_hhi: Decimal | None
    stress_loss: Decimal | None

    @property
    def priced_count(self):
        return sum(row.value is not None for row in self.rows)

    @property
    def complete(self):
        return self.total_value is not None


def fresh(observed_at, now):
    return (isinstance(observed_at, datetime) and observed_at.tzinfo is not None
            and -5 <= (now - observed_at).total_seconds() <= MAX_AGE_SECONDS)


def _positive_price(value):
    return isinstance(value, Decimal) and value.is_finite() and 0 < value <= Decimal(2**31)


def _valid_amount(value):
    return (isinstance(value, Decimal) and value.is_finite()
            and 0 <= value <= MAX_AMOUNT and value.as_tuple().exponent >= -7)


def _evidence(snapshot, now):
    if (not isinstance(snapshot, AccountSnapshot) or snapshot.network not in HORIZON
            or not valid_account(snapshot.account_id) or type(snapshot.ledger) is not int
            or snapshot.ledger < 1 or not fresh(snapshot.observed_at, now)):
        raise PortfolioError("Current account observation unavailable or stale. Refresh account assets.")
    holdings, pools = {}, {}
    native_count = 0
    for balance in snapshot.balances:
        if not _valid_amount(balance.amount):
            raise PortfolioError("Invalid account balance evidence.")
        if balance.kind == "liquidity_pool_shares":
            if (balance.issuer in pools or len(balance.issuer) != 64
                    or any(c not in "0123456789abcdef" for c in balance.issuer)):
                raise PortfolioError("Ambiguous or invalid pool-share evidence.")
            pools[balance.issuer] = balance.amount
            continue
        try:
            if balance.kind == "native":
                if balance.code != "XLM" or balance.issuer:
                    raise ValueError
                native_count += 1
            elif (balance.kind not in ("credit_alphanum4", "credit_alphanum12")
                  or not balance.issuer or (len(balance.code) <= 4) != (balance.kind == "credit_alphanum4")):
                raise ValueError
            identity = asset_text(asset(balance.code, balance.issuer))
        except (WalletOperationError, ValueError):
            raise PortfolioError("Invalid exact account asset identity.") from None
        if identity in holdings:
            raise PortfolioError("Ambiguous account asset evidence.")
        if any(value is not None and not _valid_amount(value)
               for value in (balance.selling_liabilities, balance.buying_liabilities)):
            raise PortfolioError("Invalid account liability evidence.")
        holdings[identity] = balance
    if native_count != 1:
        raise PortfolioError("Missing or ambiguous native asset evidence.")
    return holdings, pools


def _underlying(pools, records, observed_at, account_observed_at, now):
    result = defaultdict(Decimal)
    unresolved = []
    active = {key: amount for key, amount in pools.items() if amount > 0}
    by_pool = defaultdict(list)
    for row in records:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            by_pool[row["id"]].append(row)
    for key, amount in sorted(active.items()):
        if (not fresh(observed_at, now) or observed_at < account_observed_at):
            unresolved.append((key, "Missing, stale or earlier pool observation"))
            continue
        if len(by_pool[key]) != 1:
            unresolved.append((key, "Missing or ambiguous pool observation"))
            continue
        row = by_pool[key][0]
        try:
            if _decimal(row.get("my_shares")) != amount:
                raise WalletOperationError("Share balance mismatch.")
            pool = _pool_observation(row)
            if pool.pool_id != key:
                raise WalletOperationError("Pool identity mismatch.")
            quantities = _withdraw_estimates(pool, amount)
        except (WalletOperationError, ValueError, ArithmeticError):
            unresolved.append((key, "Invalid pool reserves or share evidence"))
            continue
        for reserve, quantity in zip((pool.first, pool.second), quantities):
            result[asset_text(reserve)] += quantity
    return result, tuple(unresolved)


def build_exposure(snapshot, *, pool_records=(), pool_observed_at=None,
                   quote="XLM", scanner=scan_watchlist, clock=None):
    """Bounded direct-book mark of positive gross account + underlying LP exposure.

    No signing, order execution, cross-market inference, dollar assumptions or
    portfolio history. Midpoints are indicative, not executable proceeds.
    """
    clock = clock or (lambda: datetime.now(timezone.utc))
    start = clock()
    holdings, pools = _evidence(snapshot, start)
    try:
        quote = asset_text(parse_asset(quote))
    except WalletOperationError:
        raise PortfolioError("Use native XLM or CODE:PUBLIC_ISSUER as the quote.") from None
    with localcontext() as ctx:
        ctx.prec = 60
        underlying, unresolved = _underlying(pools, pool_records, pool_observed_at,
                                              snapshot.observed_at, start)
        identities = sorted(key for key in set(holdings) | set(underlying)
                            if (holdings[key].amount if key in holdings else 0) + underlying[key] > 0)
        requested = [key for key in identities if key != quote][:MAX_WATCH]
        prices = {}
        market_ledger = market_closed_at = None
        if requested:
            try:
                report = scanner(snapshot.network, [exact_pair(key, quote) for key in requested])
                if (report.network == snapshot.network and type(report.ledger) is int
                        and report.ledger >= snapshot.ledger
                        and fresh(report.ledger_closed_at, clock())):
                    market_ledger, market_closed_at = report.ledger, report.ledger_closed_at
                    for key in requested:
                        matches = [row for row in report.rows if row.pair == (key, quote)]
                        if len(matches) == 1:
                            prices[key] = matches[0]
            except (WalletOperationError, ValueError, ArithmeticError):
                pass
        now = clock()
        _evidence(snapshot, now)
        if any(underlying.values()) and not fresh(pool_observed_at, now):
            raise PortfolioError("Pool observations expired during valuation. Refresh account assets.")
        if not fresh(market_closed_at, now):
            prices.clear()
            market_ledger = market_closed_at = None
        entries = []
        known_value = Decimal(0)
        states = {"EMPTY", "ONE_SIDED", "CROSSED", "NOT_SCANNED", "UNAVAILABLE"}
        for key in identities:
            balance = holdings.get(key)
            direct = balance.amount if balance else Decimal(0)
            lp = underlying[key]
            row = prices.get(key)
            rate = spread = observed = None
            if key == quote:
                status, rate, observed = "QUOTE_UNIT", Decimal(1), snapshot.observed_at
            elif key not in requested:
                status = "NOT_SCANNED"
            elif row is not None and row.state == "NOT_SCANNED":
                status = "NOT_SCANNED"
            elif row is None or not fresh(row.observed_at, now) or row.observed_at < market_closed_at:
                status = "UNAVAILABLE"
            elif (row.state == "READY" and all(_positive_price(v) for v in (row.bid, row.ask, row.midpoint))
                  and row.bid <= row.midpoint <= row.ask
                  and isinstance(row.spread_bps, Decimal) and row.spread_bps.is_finite()
                  and 0 <= row.spread_bps <= 20000):
                status, rate, spread, observed = "READY", row.midpoint, row.spread_bps, row.observed_at
            else:
                status = row.state if row.state in states else "UNAVAILABLE"
            value = None if rate is None else (direct+lp)*rate
            if value is not None:
                known_value += value
            entries.append((key, direct, lp, balance.selling_liabilities if balance else None,
                            balance.buying_liabilities if balance else None, balance.authorized if balance else None,
                            status, rate, value, spread, observed))
        complete = not unresolved and all(row[8] is not None for row in entries)
        subtotal = known_value if complete or any(row[8] is not None for row in entries) else None
        rows = tuple(ExposureRow(*row, row[8]/known_value if complete and known_value else None)
                     for row in entries)
        weights = [row.weight for row in rows if row.weight is not None]
        # Static illustration only, not forecast, VaR, or stress on executable liquidity.
        stress = (sum((row.value for row in rows if row.asset != quote), Decimal(0))*Decimal("0.1")
                  if complete else None)
        return ExposureReport(snapshot.network, snapshot.account_id, quote, snapshot.ledger,
                              snapshot.observed_at, pool_observed_at, market_ledger, market_closed_at, now,
                              rows, unresolved, subtotal, known_value if complete else None,
                              max(weights) if weights else None,
                              sum((w*w for w in weights), Decimal(0)) if weights else None, stress)

