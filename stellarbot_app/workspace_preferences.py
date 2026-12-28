"""Local, allow-listed presentation settings. Never contains keys/order intents."""
import json

from PySide6.QtCore import QSettings

from stellarbot_app.public_account import valid_account
from stellarbot_app.market_watchlist import exact_pair, pair_text
from stellarbot_app.research import ResearchConfig, ResearchError, StrategySpec, validate_assignment

WORKSPACES=("Dashboard","Account Assets","Market Assets","OrderBook","DexCharting",
            "Risk Management","Offers","Effects","Transactions","History","Analysis",
            "Forex News","Strategies","Liquidity Pool","Payments","Ledger")
CHARTS=("candle","line","bar","renko","heikin-ashi")
INTERVALS=(300,900,3600,14400,86400)
ACTIVITY=("Bot activity","Recent market trades","My open offers","My trade history","Wallet assets")
PANELS=("markets","depth","ticket","activity","notebook","scroll")


def _enum(values):
    return lambda v: type(v) in (str,int) and v in values


def _boolean(v):
    return type(v) is bool


def _numbers(v,count,low,high):
    return (isinstance(v,list) and len(v)==count and all(type(i) is int and low<=i<=high for i in v))


def _float_geometry(v):
    return (isinstance(v,list) and len(v)==4 and all(type(i) is int for i in v)
            and all(-32768<=i<=32768 for i in v[:2])
            and all(200<=i<=8192 for i in v[2:]))


def _pair(v):
    if not isinstance(v,list) or len(v)!=2 or any(not isinstance(x,str) or len(x)>80 for x in v):
        return False
    try:
        return list(pair_text(exact_pair(*v)))==v
    except (ValueError,TypeError):
        return False


def _charts(v):
    if not isinstance(v,list) or len(v)>8:
        return False
    entries=set()
    for x in v:
        if not isinstance(x,dict) or set(x)!={"pair","kind"} or not _pair(x["pair"]) or x["kind"] not in CHARTS:
            return False
        key=(*x["pair"],x["kind"])
        if key in entries:
            return False
        entries.add(key)
    if sum(x[-1]=="candle" for x in entries)>4:
        return False
    return all((*x[:2],"candle") in entries for x in entries)


def _active_chart(v):
    return (isinstance(v,dict) and set(v)=={"pair","kind"} and _pair(v["pair"])
            and type(v["kind"]) is str and v["kind"] in CHARTS)


def _panels(v):
    return isinstance(v,dict) and set(v)==set(PANELS) and all(_boolean(x) for x in v.values())


def _config(v):
    if not isinstance(v,dict) or set(v)!=set(ResearchConfig().__dict__):
        return False
    try:
        ResearchConfig(**v).values()
        return True
    except (ResearchError,TypeError,ValueError,ArithmeticError):
        return False

def _strategies(value):
    if not isinstance(value,list) or len(value)>12:
        return False
    specs=[StrategySpec.from_dict(item) for item in value]
    return len({item.revision for item in specs})==len(specs)


GLOBAL={
    "appearance":_enum(("dark","light")),
    "window_position":lambda v:_numbers(v,2,-32768,32768),
    "window_size":lambda v:_numbers(v,2,580,8192),
    "maximized":_boolean,
}
SCOPED={
    "workspace":_enum(WORKSPACES),
    "charts":_charts,
    "active_chart":_active_chart,
    "desk_selection":_pair,
    "chart_type":_enum(CHARTS),
    "candle_interval":_enum(INTERVALS),
    "indicators":_boolean,
    "volume":_boolean,
    "desk_preset":_enum(("desk","chart","flow","activity")),
    "desk_panels":_panels,
    "terminal_nav_collapsed":_boolean,
    "desk_panel_order":lambda v:isinstance(v,list) and len(v)==4 and set(v)=={"markets","notebook","depth","ticket"},
    "splitter":lambda v:_numbers(v,4,0,8192) and any(v),
    "dock":lambda v:_numbers(v,2,0,8192) and any(v),
    "activity":_enum(ACTIVITY),
    "market_flow_tab":_enum((0,1)),
    "float_markets_geometry":lambda v:_float_geometry(v),
    "float_depth_geometry":lambda v:_float_geometry(v),
    "float_notebook_geometry":_float_geometry,
    "float_chart_geometry":_float_geometry,
    "float_ticket_geometry":_float_geometry,
    "float_activity_geometry":_float_geometry,
    "watchlist_mode":_enum((0,1)),
    "order_side":_enum(("buy","sell")),
    "order_type":_enum(("market","limit")),
    "slippage_bps":_enum((10,25,50,100)),
    "orderbook_pair":_pair,
    "wallet_usdc":lambda v:isinstance(v,str) and v.startswith("USDC:") and _pair(["XLM",v]),
    "research_config":_config,
    "strategy_library":_strategies,
    "strategy_assignment":lambda value: value is None or bool(validate_assignment(value)),
}


class WorkspacePreferences:
    """Independent global and exact account/network UI state, with bounded JSON values."""

    SETTINGS_FACTORY=staticmethod(lambda:QSettings("StellarBot","WorkspacePreferences"))

    def __init__(self,network=None,account=None,*,settings=None):
        self.settings=settings if settings is not None else type(self).SETTINGS_FACTORY()
        self.network,self.account=network,account
        self.scope=(f"workspace/{network}/{account}" if network in ("mainnet","testnet")
                    and valid_account(account) else None)

    @classmethod
    def from_controller(cls,controller):
        return cls(getattr(controller,"network",None),getattr(controller,"account_id",None))

    def _entry(self,key):
        if key in GLOBAL:
            return "global/"+key,GLOBAL[key]
        if self.scope and key in SCOPED:
            return self.scope+"/"+key,SCOPED[key]
        return None,None

    @staticmethod
    def _valid(check,value):
        try:
            return bool(check(value))
        except (TypeError,ValueError,KeyError,ArithmeticError,AttributeError):
            return False

    def get(self,key,default=None):
        path,check=self._entry(key)
        if path is None:
            return default
        try:
            raw=self.settings.value(path)
            if not isinstance(raw,str) or len(raw)>8192:
                return default
            result=json.loads(raw)
            return result if self._valid(check,result) else default
        except (ValueError,OSError,TypeError):
            return default

    def set(self,key,value):
        path,check=self._entry(key)
        if path is None or not self._valid(check,value):
            return False
        try:
            raw=json.dumps(value,separators=(",",":"),allow_nan=False)
            if len(raw)>8192:
                return False
            if self.settings.value(path)!=raw:
                self.settings.setValue(path,raw)
                self.settings.sync()
            return self.settings.status()==QSettings.Status.NoError
        except (ValueError,OSError,TypeError):
            return False

    def pair(self,key):
        value=self.get(key)
        return exact_pair(*value) if value is not None else None

    def reset_scope(self):
        if self.scope is None:
            return False
        try:
            self.settings.remove(self.scope)
            self.settings.sync()
            return self.settings.status()==QSettings.Status.NoError
        except (OSError,ValueError):
            return False
