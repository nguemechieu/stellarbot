"""Account-scoped Classic LP history and conservative, quote-unit accounting."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext, ROUND_DOWN
import re
from time import monotonic

import requests

from stellarbot_app.public_account import valid_account
from stellarbot_app.wallet_operations import (
    MAX_AMOUNT, PASSPHRASES, PoolObservation, WalletOperationError, _account,
    _decimal, _get, _get_pool, _integer, _pool_id, _pool_observation, asset_text, parse_asset,
)

PAGE_SIZE = 200
MAX_PAGES = 10
MAX_POOLS = 20
HISTORY_SECONDS = 50
ZERO = Decimal(0)


@dataclass(frozen=True)
class PoolFlow:
    cursor: str
    observed_at: datetime
    kind: str
    pool_id: str
    asset_a: str
    asset_b: str
    shares: Decimal | None
    amount_a: Decimal | None
    amount_b: Decimal | None
    rate: Decimal | None


@dataclass(frozen=True)
class PoolPosition:
    pool_id: str
    asset_a: str
    asset_b: str
    shares: Decimal
    state: str
    reason: str
    deposited_a: Decimal
    deposited_b: Decimal
    withdrawn_a: Decimal
    withdrawn_b: Decimal
    basis_a: Decimal | None = None
    basis_b: Decimal | None = None
    basis_quote: Decimal | None = None
    reserve_a: Decimal | None = None
    reserve_b: Decimal | None = None
    value_quote: Decimal | None = None
    realized_quote: Decimal | None = None
    unrealized_quote: Decimal | None = None
    hold_difference_quote: Decimal | None = None


@dataclass(frozen=True)
class PortfolioReport:
    network: str
    account: str
    observed_at: datetime
    history_complete: bool
    history_reason: str
    scanned_effects: int
    latest_ledger: int
    flows: tuple[PoolFlow, ...]
    positions: tuple[PoolPosition, ...]


def _cursor(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,10}",value):
        raise WalletOperationError("Invalid effect paging token.")
    return tuple(int(part) for part in value.split("-"))


def _stamp(value):
    try:
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        if result.tzinfo is None:
            raise ValueError
        return result.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError,OverflowError):
        raise WalletOperationError("Invalid effect timestamp.") from None


def _bounded_amount(value):
    parsed=_decimal(value)
    if parsed>MAX_AMOUNT:
        raise WalletOperationError("Effect amount exceeds Stellar range.")
    return parsed


def _amounts(entries,pool):
    if not isinstance(entries,list) or len(entries)!=2:
        raise WalletOperationError("Effect reserve amounts unavailable.")
    amounts={}
    for row in entries:
        if not isinstance(row,dict):
            raise WalletOperationError("Invalid effect reserve.")
        raw=row.get("asset")
        exact=asset_text(parse_asset("XLM" if raw=="native" else raw))
        if exact in amounts:
            raise WalletOperationError("Duplicate effect reserve.")
        amounts[exact]=_bounded_amount(row.get("amount"))
    a,b=asset_text(pool.first),asset_text(pool.second)
    if set(amounts)!={a,b}:
        raise WalletOperationError("Effect reserve identity mismatch.")
    return amounts[a],amounts[b]


def parse_flow(row):
    kind=row.get("type")
    if kind not in ("liquidity_pool_deposited","liquidity_pool_withdrew","liquidity_pool_revoked"):
        return None
    token=row.get("paging_token")
    _cursor(token)
    stamp=_stamp(row.get("created_at"))
    pool=_pool_observation(row.get("liquidity_pool"))
    asset_a,asset_b=asset_text(pool.first),asset_text(pool.second)
    if kind=="liquidity_pool_revoked":
        # Revoked reserves can become claimable balances, not a normal withdrawal.
        return PoolFlow(token,stamp,"REVOKED",pool.pool_id,asset_a,asset_b,None,None,None,None)
    deposit=kind=="liquidity_pool_deposited"
    shares=_bounded_amount(row.get("shares_received" if deposit else "shares_redeemed"))
    a,b=_amounts(row.get("reserves_deposited" if deposit else "reserves_received"),pool)
    if shares<=0 or (deposit and (a<=0 or b<=0)):
        raise WalletOperationError("Invalid share-changing effect.")
    with localcontext() as ctx:
        ctx.prec=60
        # Use the observed pool reserve ratio. For final withdrawals that empty
        # the pool, the actual positive redeemed amounts provide an implied rate.
        rate=pool.reserve_b/pool.reserve_a if pool.reserve_a>0 and pool.reserve_b>0 else b/a if a>0 and b>0 else None
    return PoolFlow(token,stamp,"DEPOSIT" if deposit else "WITHDRAW",pool.pool_id,asset_a,asset_b,shares,a,b,rate)


def _account_shares(row):
    result={}
    for item in row["balances"]:
        if not isinstance(item,dict):
            raise WalletOperationError("Invalid account balance.")
        if item.get("asset_type")=="liquidity_pool_shares":
            pool=_pool_id(item.get("liquidity_pool_id"))
            if pool in result:
                raise WalletOperationError("Duplicate account pool share balance.")
            result[pool]=_bounded_amount(item.get("balance"))
    return result


def _page(network,account,getter,limit,cursor=None):
    params={"order":"desc","limit":limit}
    if cursor is not None:
        _cursor(cursor)
        params["cursor"]=cursor
    body=_get(network,"/accounts/"+account+"/effects",getter,params)
    embedded=body.get("_embedded")
    rows=embedded.get("records") if isinstance(embedded,dict) else None
    if not isinstance(rows,list) or len(rows)>limit:
        raise WalletOperationError("Invalid account effect page.")
    previous=_cursor(cursor) if cursor else None
    for row in rows:
        if not isinstance(row,dict) or row.get("account")!=account:
            raise WalletOperationError("Effect account scope mismatch.")
        if not isinstance(row.get("type"),str) or not row["type"]:
            raise WalletOperationError("Invalid account effect type.")
        token=_cursor(row.get("paging_token"))
        if previous is not None and token>=previous:
            raise WalletOperationError("Effect pagination did not advance.")
        previous=token
    return rows


def _rate_totals(flows):
    deposited_a=deposited_b=withdrawn_a=withdrawn_b=ZERO
    for flow in flows:
        if flow.kind=="DEPOSIT":
            deposited_a+=flow.amount_a
            deposited_b+=flow.amount_b
        elif flow.kind=="WITHDRAW":
            withdrawn_a+=flow.amount_a
            withdrawn_b+=flow.amount_b
    return deposited_a,deposited_b,withdrawn_a,withdrawn_b


def calculate_positions(flows,holdings,pools,history_complete,history_reason=""):
    """Weighted-average token and modeled quote basis, only for reconciled history."""
    groups={}
    for flow in flows:
        groups.setdefault(flow.pool_id,[]).append(flow)
    positions=[]
    with localcontext() as ctx:
        ctx.prec=60
        for pool_id in sorted(set(groups)|set(holdings)):
            events=groups.get(pool_id,[])
            pool=pools.get(pool_id)
            shares=holdings.get(pool_id,ZERO)
            identities={(event.asset_a,event.asset_b) for event in events}
            if pool:
                identities.add((asset_text(pool.first),asset_text(pool.second)))
            asset_a,asset_b=next(iter(identities)) if len(identities)==1 else ("Unknown","Unknown")
            totals=_rate_totals(events)
            current_a=current_b=value=None
            if shares==0:
                current_a=current_b=value=ZERO
            elif pool and 0<shares<=pool.total_shares:
                # Round amounts down as approximate redeemable reserve quantities.
                current_a=(pool.reserve_a*shares/pool.total_shares).quantize(Decimal("0.0000001"),rounding=ROUND_DOWN)
                current_b=(pool.reserve_b*shares/pool.total_shares).quantize(Decimal("0.0000001"),rounding=ROUND_DOWN)
                if pool.reserve_a>0:
                    value=current_a*pool.reserve_b/pool.reserve_a+current_b
            reason=(history_reason or "History incomplete.") if not history_complete else ""
            if len(identities)!=1:
                reason="Exact reserve identities unavailable or inconsistent."
            if any(event.kind=="REVOKED" for event in events):
                reason="Issuer revocation observed; claimable-balance settlement is not modeled."
            remaining=basis_a=basis_b=basis_quote=realized=ZERO
            quote_available=True
            if not reason:
                for event in events:
                    if event.rate is None:
                        quote_available=False
                    if event.kind=="DEPOSIT":
                        remaining+=event.shares
                        basis_a+=event.amount_a
                        basis_b+=event.amount_b
                        if quote_available:
                            basis_quote+=event.amount_a*event.rate+event.amount_b
                    elif event.kind=="WITHDRAW":
                        if not 0<event.shares<=remaining:
                            reason="Withdrawal exceeds previously observed shares."
                            break
                        fraction=event.shares/remaining
                        if quote_available:
                            released=basis_quote*fraction
                            basis_quote-=released
                            realized+=event.amount_a*event.rate+event.amount_b-released
                        basis_a-=basis_a*fraction
                        basis_b-=basis_b*fraction
                        remaining-=event.shares
                if not reason and remaining!=shares:
                    reason="Replayed shares do not match the observed account balance."
            if reason or not history_complete:
                positions.append(PoolPosition(pool_id,asset_a,asset_b,shares,"PARTIAL",reason or "History incomplete",*totals,
                    reserve_a=current_a,reserve_b=current_b,value_quote=value))
                continue
            unrealized=value-basis_quote if quote_available and value is not None else None
            hold_difference=None
            if pool and value is not None and pool.reserve_a>0:
                hold_difference=value-(basis_a*pool.reserve_b/pool.reserve_a+basis_b)
            positions.append(PoolPosition(pool_id,asset_a,asset_b,shares,"RECONCILED",
                "Pool-rate estimates exclude network fees and do not isolate earned LP fees."
                if quote_available else "Missing event rate; monetary estimates unavailable.",*totals,
                basis_a,basis_b,basis_quote if quote_available else None,current_a,current_b,value,
                realized if quote_available else None,unrealized,hold_difference))
    return tuple(positions)


def fetch_portfolio(network,account,*,getter=None):
    """Scan retained effects from newest to the current account's creation.

    A truncated, changed or mismatched observation cannot produce cost/P&L.
    A current pool snapshot is independent observation, never an execution quote.
    """
    getter=requests.get if getter is None else getter
    if network not in PASSPHRASES or not valid_account(account):
        raise WalletOperationError("Invalid network or account.")
    root=_get(network,"/",getter)
    if root.get("network_passphrase")!=PASSPHRASES[network]:
        raise WalletOperationError("Horizon network mismatch.")
    latest=_integer(root.get("history_latest_ledger"))
    if latest<=0:
        raise WalletOperationError("Latest provider ledger unavailable.")
    start_account=_account(network,account,getter)
    holdings=_account_shares(start_account)
    cursor=head=None
    complete=False
    reason="Account creation not found within retained history or the configured scan limit."
    scanned=0
    flows=[]
    deadline=monotonic()+HISTORY_SECONDS
    try:
        for _ in range(MAX_PAGES):
            if monotonic()>deadline:
                reason="History scan time limit reached."
                break
            rows=_page(network,account,getter,PAGE_SIZE,cursor)
            if not rows:
                break
            if head is None:
                head=rows[0]["paging_token"]
            for row in rows:
                scanned+=1
                if row.get("type")=="account_created":
                    _stamp(row.get("created_at"))
                    complete=True
                    reason=""
                    break
                typ=row.get("type")
                if isinstance(typ,str) and typ.startswith("liquidity_pool_") and typ not in {
                    "liquidity_pool_deposited","liquidity_pool_withdrew","liquidity_pool_revoked",
                    "liquidity_pool_trade","liquidity_pool_created","liquidity_pool_removed"}:
                    raise WalletOperationError("Unsupported liquidity effect; accounting incomplete.")
                flow=parse_flow(row)
                if flow:
                    flows.append(flow)
            if complete:
                break
            cursor=rows[-1]["paging_token"]
    except WalletOperationError as exc:
        complete=False
        reason=str(exc)
    pools={}
    for pool_id in sorted(holdings)[:MAX_POOLS]:
        if monotonic()>deadline:
            break
        try:
            pools[pool_id]=_get_pool(network,pool_id,getter)
        except WalletOperationError:
            continue
    try:
        end_account=_account(network,account,getter)
        end_holdings=_account_shares(end_account)
        end_head=_page(network,account,getter,1)
        end_cursor=end_head[0]["paging_token"] if end_head else None
        end_root=_get(network,"/",getter)
        end_latest=_integer(end_root.get("history_latest_ledger"))
        if (end_root.get("network_passphrase")!=PASSPHRASES[network] or end_latest<latest
                or end_holdings!=holdings or start_account.get("last_modified_ledger")!=end_account.get("last_modified_ledger")
                or end_cursor!=head):
            complete=False
            reason="Account observation changed during scan; refresh before accounting."
            # A changed account may make the earlier pool observations stale.
            pools={}
            holdings=end_holdings
        latest=end_latest
    except WalletOperationError:
        complete=False
        reason="Account history could not be reconciled after acquisition."
        pools={}
    flows.reverse()
    positions=calculate_positions(flows,holdings,pools,complete,reason)
    return PortfolioReport(network,account,datetime.now(timezone.utc),complete,reason,scanned,latest,tuple(flows),positions)
