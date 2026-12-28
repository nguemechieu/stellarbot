"""Explicit single-start authorization; no confirmation for individual conversions."""
from time import time
from decimal import Decimal, InvalidOperation
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QComboBox,QLineEdit,QSpinBox,QPushButton
from src.modules.frames.workspace_ui import label,status_message
from stellarbot_app.market_labels import pair_labels,pair_key,pair_tooltip
from stellarbot_app.market_watchlist import terminal_pairs,pair_text
from stellarbot_app.wallet_operations import WalletOperationError
from src.modules.engine.bot_execution import BotMandate,network_allowed
from stellarbot_app.workspace_preferences import WorkspacePreferences
from stellarbot_app.research import validate_assignment


class BotMandateDialog(QDialog):
    def __init__(self,controller):
        super().__init__(controller)
        self.controller=controller
        self.scope=(controller.network,controller.account_id)
        self.bot=controller.bot
        self.assignment=WorkspacePreferences.from_controller(controller).get("strategy_assignment")
        self.strategy=validate_assignment(self.assignment) if self.assignment else None
        self.setWindowTitle("Authorize automated Stellar trading")
        self.resize(640,420)
        layout=QVBoxLayout(self)
        layout.addWidget(label(f"{self.scope[0].upper()} · AUTOMATED FUNDED SPOT","workspaceHeading"))
        layout.addWidget(label(
            f"Assigned strategy: {self.strategy.name} · {self.strategy.family} · revision {self.strategy.revision[:12]}"
            if self.strategy else "Original MACD/RSI strategy on the last completed 1-hour candle."))
        if self.assignment:
            layout.addWidget(label(f"Paper backtest dataset {self.assignment['dataset_sha256'][:12]}… is hypothetical; live sizing and limits below are independently authorized."))
        layout.addWidget(label("Once authorized, the bot may convert assets without individual prompts, until the limits, stop button or signing-session expiry. No resting offers, margin, loans or external recipient. Network fees may be charged even if an operation fails."))
        form=QFormLayout()
        self.market=QComboBox()
        pairs=terminal_pairs(self.bot._create_trading_pairs())
        if self.assignment:
            pairs=[pair for pair in pairs if list(pair_text(pair))==self.assignment["pair"]]
        names=pair_labels(pairs)
        for pair in pairs:
            self.market.addItem(names[pair_key(pair)],pair)
            self.market.setItemData(self.market.count()-1,pair_tooltip(pair),Qt.ItemDataRole.ToolTipRole)
        self.quantity=QLineEdit("1")
        self.quote_cap=QLineEdit("1")
        self.quantity.setMaxLength(20)
        self.quote_cap.setMaxLength(20)
        self.slippage=QSpinBox()
        self.slippage.setRange(1,100)
        self.slippage.setValue(50)
        self.orders=QSpinBox()
        self.orders.setRange(1,5)
        self.orders.setValue(1)
        self.minutes=QSpinBox()
        self.minutes.setRange(1,max(1,controller.signing_remaining()//60))
        self.minutes.setValue(min(5,self.minutes.maximum()))
        for name,widget in (
            ("Exact market",self.market),("Base quantity per conversion",self.quantity),
            ("Maximum quote value per conversion",self.quote_cap),("Maximum slippage / spread (bps)",self.slippage),
            ("Maximum attempted conversions",self.orders),("Authorization minutes",self.minutes)):
            form.addRow(name,widget)
        layout.addLayout(form)
        self.budget=label("")
        layout.addWidget(self.budget)
        for widget in (self.quantity,self.quote_cap):
            widget.textChanged.connect(self.update_budget)
        self.orders.valueChanged.connect(self.update_budget)
        self.market.currentIndexChanged.connect(self.update_budget)
        self.update_budget()
        self.notice=label("Mainnet requires both app wallet and automated-bot opt-ins; Testnet authorization uses test assets.", "workspaceStatus")
        layout.addWidget(self.notice)
        if self.assignment and not pairs:
            self.notice.setText("Assigned exact market is not available on this account. Review the assignment.")
        start=QPushButton("Authorize and start · no per-order prompts")
        start.clicked.connect(self.start)
        start.setEnabled(network_allowed(self.scope[0]) and bool(pairs)
                         and not controller.offline and controller.signing_remaining()>=60)
        layout.addWidget(start)
        close=QPushButton("Cancel")
        close.clicked.connect(self.reject)
        layout.addWidget(close)

    def update_budget(self,*_):
        try:
            pair=self.market.currentData()
            if pair is None:
                raise ValueError
            from stellarbot_app.wallet_operations import amount
            q=amount(self.quantity.text())
            cap=amount(self.quote_cap.text())
            if not q.is_finite() or not cap.is_finite() or q<=0 or cap<=0:
                raise ValueError
            self.budget.setText(f"Maximum attempted quantity: {q*self.orders.value():f} {pair[0].code}; "
                f"maximum quote budget: {cap*self.orders.value():f} {pair[1].code}; "
                f"maximum network fees: {Decimal('.01')*self.orders.value():f} XLM.")
        except (InvalidOperation,ValueError,ArithmeticError):
            self.budget.setText("Enter valid positive trading limits.")

    def start(self):
        c=self.controller
        if c.bot is not self.bot or (c.network,c.account_id)!=self.scope:
            status_message(self.notice,"Account or network changed.","unavailable")
            return
        try:
            if WorkspacePreferences.from_controller(c).get("strategy_assignment")!=self.assignment:
                raise WalletOperationError("Strategy assignment changed. Reopen the authorization dialog.")
            pair=self.market.currentData()
            remaining=c.signing_remaining()
            if not pair or remaining<60:
                raise WalletOperationError("Sign in again or select an exact market.")
            base,quote=pair_text(pair)
            mandate=BotMandate(*self.scope,base,quote,self.quantity.text().strip(),self.quote_cap.text().strip(),
                self.slippage.value(),self.orders.value(),int(time())+min(remaining-2,self.minutes.value()*60),self.strategy)
            mandate.validate()
            c.start_automated_bot(mandate)
        except (WalletOperationError,RuntimeError) as exc:
            status_message(self.notice,str(exc),"unavailable")
            return
        self.accept()
