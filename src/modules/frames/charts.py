"""Original DEX chart manager, preserving all five chart types and exact pair identity."""
import pandas as pd
from stellarbot_app.market_labels import pair_key, pair_label, pair_labels, pair_tooltip
from stellarbot_app.market_watchlist import terminal_pairs, exact_pair, pair_text
from stellarbot_app.workspace_preferences import WorkspacePreferences
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtWidgets import QFrame,QVBoxLayout,QHBoxLayout
from src.modules.frames.bar_chart import BarChart
from src.modules.frames.orderbook_frame import OrderBookFrame
from src.modules.frames.candles_stick_chart import DexTradingChart
from src.modules.frames.heikin_ashi import HeikinAshi
from src.modules.frames.line_chart import LineChart
from src.modules.frames.renko import Renko
from src.modules.frames.workspace_ui import style_layout,label,secondary,status_message
from src.modules.frames.dex_appearance import dex_style
from src.modules.frames.dex_terminal_panels import MarketRail, OrderTicket, RecentTrades, WalletBalanceStrip, BotActivity


DESK_PANELS = {"markets": "Watchlist", "notebook": "Charts", "depth": "Market flow",
               "ticket": "Order ticket", "activity": "Account activity"}
DEFAULT_PANEL_ORDER = ("markets", "notebook", "depth", "ticket")


class Charts(QFrame):
    def __init__(self,parent=None,controller=None):
        super().__init__(parent)
        self.controller=controller
        self.bot=controller.bot
        self.preferences=WorkspacePreferences.from_controller(controller)
        self._restoring=True
        self._loading_catalog=False
        self._applying_preset=False
        self._floating={}
        self._floating_charts={}
        self._float_sizes=None
        self._preset_mode="desk"
        self.chart_type=self.preferences.get("chart_type","candle")
        self.available_charts={"bar":BarChart,"candle":DexTradingChart,"heikin-ashi":HeikinAshi,"line":LineChart,"renko":Renko}
        self._evidence={}
        self._pair_labels={}
        self._custom_pairs=[]
        outer=style_layout(self)
        outer.setContentsMargins(0,0,0,0)
        self.scroll=QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.content=QtWidgets.QWidget()
        self.scroll.setWidget(self.content)
        self.content.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self._fit_pending=False
        # The desk scrolls independently. The lower activity tabs and
        # workspace presets must not scroll off-screen with the chart.
        self.scroll.setMinimumHeight(120)
        layout=style_layout(self.content)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
        self.content.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Ignored)
        layout.setContentsMargins(4,4,4,4)
        layout.setSpacing(4)
        self.setStyleSheet(dex_style(controller,"""
            QDialog#dexFloating { background:#111820; }
            QFrame#dexPanel { background:#111820; border:1px solid #35414F; border-radius:2px; }
            QFrame#dexWalletStrip { background:#141C26; border:1px solid #35414F; border-radius:2px; }
            QLabel#dexPanelTitle { font-size:12px; font-weight:700; color:#FFB44B; }
            QLabel#dexBalance, QLabel#dexMarketSummary { color:#F1F5F9; font-weight:600; }
            QLabel#workspaceChip { padding:2px 5px; border-radius:3px; }
            QPushButton { padding:3px 7px; min-height:18px; }
            QLineEdit, QComboBox { padding:3px 5px; min-height:18px; }
            QLabel#workspaceStatus { padding:4px 6px; }
            QTabBar::tab { background:#1B2838; color:#DCE8F5; border:1px solid #3C4B5A; padding:3px 6px; }
            QTabBar::tab:selected { background:#15446A; color:#FFFFFF; border-color:#7097BB; }
            QPushButton[secondary="true"] { border-radius:3px; }
            QPushButton[dexPreset="true"] { background:#FFB44B; color:#17202A; }
            QPushButton[side="buy"] { background:#116F59; color:#F3FFFA; }
            QPushButton[side="sell"] { background:#9D4052; color:#FFF4F6; }
            QPushButton[side]:disabled { background:#23374C; color:#8DA4B9; }
            QPushButton#dexBuySide { background:#173C38; color:#C9F8E7; border:1px solid #377E70; }
            QPushButton#dexBuySide:checked { background:#147961; color:#FFFFFF; border:2px solid #80EBD8; }
            QPushButton#dexSellSide { background:#472D3A; color:#FBE0E4; border:1px solid #956171; }
            QPushButton#dexSellSide:checked { background:#A74458; color:#FFFFFF; border:2px solid #F6A9B6; }
        """))
        self.session_label=label(f"STELLAR · {controller.network.upper()} · SPOT", "workspaceChip")
        self.session_label.setWordWrap(False)
        self.session_label.setToolTip(f"Native Stellar order book · funded spot only\n{controller.account_id}")
        self.wallet_balances=WalletBalanceStrip(self,controller,self.bot,self._show_wallet_assets)
        self.wallet_scroll=QtWidgets.QScrollArea(self)
        self.wallet_scroll.setFrameShape(QFrame.NoFrame)
        self.wallet_scroll.setWidgetResizable(True)
        self.wallet_scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.wallet_scroll.setWidget(self.wallet_balances)
        self.wallet_scroll.setFixedHeight(max(34,self.wallet_balances.minimumSizeHint().height()+4))
        outer.addWidget(self.wallet_scroll)
        toolbar=QHBoxLayout()
        self.assets_combobox1=QtWidgets.QComboBox()
        self.assets_combobox2=QtWidgets.QComboBox()
        self.assets_combobox1.setMinimumContentsLength(6)
        self.assets_combobox1.setAccessibleName("Base asset")
        self.assets_combobox2.setAccessibleName("Quote asset")
        self.assets_combobox2.setMinimumContentsLength(8)
        self.chart_type_combobox=QtWidgets.QComboBox()
        self.chart_type_combobox.addItems(["candle","line","bar","renko","heikin-ashi"])
        self.chart_type_combobox.setCurrentText(self.chart_type)
        self.chart_type_combobox.currentTextChanged.connect(self.update_chart_type)
        toolbar.addWidget(self.assets_combobox1)
        toolbar.addWidget(self.assets_combobox2)
        toolbar.addWidget(self.chart_type_combobox)
        toolbar.addWidget(secondary("+ Chart",self.add_chart))
        reverse=secondary("⇄",self._reverse)
        reverse.setAccessibleName("Reverse pair")
        reverse.setToolTip("Reverse active market pair")
        toolbar.addWidget(reverse)
        chart_tools=secondary("Tools")
        chart_tools.setAccessibleName("Chart and market tools")
        tools_menu=QtWidgets.QMenu(chart_tools)
        chart_tools.setMenu(tools_menu)
        tools_menu.addAction("Remove active chart",self.remove_chart)
        tools_menu.addAction("Refresh all charts",self.sync_all_charts)
        tools_menu.addAction("Float / dock active chart",self._toggle_active_chart)
        tools_menu.addAction("Watchlist & alerts…",self._watchlist)
        tools_menu.addAction("Technical analysis…",self._analysis)
        toolbar.addWidget(chart_tools)
        toolbar.addStretch(1)
        toolbar.addWidget(self.session_label)
        layout.addLayout(toolbar)
        controls=QHBoxLayout()
        self.desk_preset=secondary("Desk",lambda:self._preset("desk"))
        self.chart_preset=secondary("Charts",lambda:self._preset("chart"))
        self.flow_preset=secondary("Book",lambda:self._preset("flow"))
        self.activity_preset=secondary("Activity",lambda:self._preset("activity"))
        for button in (self.desk_preset,self.chart_preset,self.flow_preset,self.activity_preset):
            controls.addWidget(button)
        self.book_summary=label("Book: awaiting market","dexMarketSummary")
        controls.addWidget(self.book_summary,1)
        self.panel_menu=secondary("Panels")
        self.panel_menu.setAccessibleName("Trading desk panel controls")
        controls.addWidget(self.panel_menu)
        outer.addLayout(controls)
        self.markets_toggle=secondary("Hide markets",lambda:self._toggle_panel(self.markets,self.markets_toggle,"markets"))
        self.markets_toggle.setParent(self)
        self.markets_toggle.hide()
        self.notebook=QtWidgets.QTabWidget()
        self.notebook.setTabsClosable(True)
        self.notebook.setMovable(True)
        self.notebook.setDocumentMode(True)
        self.notebook.setUsesScrollButtons(True)
        self.notebook.setAccessibleName("Chart deck")
        self.notebook.tabBar().tabMoved.connect(lambda *_:self._save_charts())
        self.notebook.tabBar().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.notebook.tabBar().customContextMenuRequested.connect(self._chart_tab_menu)
        self.chart_toggle=secondary("Hide charts",lambda:self._toggle_panel(self.notebook,self.chart_toggle,"notebook"))
        self.chart_toggle.setParent(self)
        self.chart_toggle.hide()
        self.notebook.tabCloseRequested.connect(self.remove_chart_index)
        stats=QHBoxLayout()
        self.market_metric=label("Market —","workspaceChip")
        self.close_metric=label("Last completed close —","workspaceChip")
        self.change_metric=label("Window change —","workspaceChip")
        for metric in (self.market_metric,self.close_metric,self.change_metric):
            stats.addWidget(metric,1)
        layout.addLayout(stats)
        self.markets=MarketRail(self,controller,self.open_market)
        self.depth=OrderBookFrame(self,controller,embedded=True)
        self.depth.setMinimumWidth(200)
        self.depth.observation_changed.connect(self._book_summary_changed)
        self.recent=RecentTrades(self,controller)
        self.market_flow=QtWidgets.QTabWidget()
        self.market_flow.setAccessibleName("Market depth and recent trades")
        self.market_flow.setMinimumWidth(220)
        self.market_flow.addTab(self.depth,"Order book")
        self.market_flow.addTab(self.recent,"Recent trades")
        self.market_flow.setCurrentIndex(self.preferences.get("market_flow_tab",0))
        self.market_flow.currentChanged.connect(self._flow_changed)
        self.ticket=OrderTicket(self,controller,self.bot)
        self.depth.price_selected.connect(self.ticket.use_price)
        self.splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        for panel in (self.markets,self.notebook,self.market_flow,self.ticket):
            self.splitter.addWidget(panel)
        for index in range(4):
            self.splitter.setCollapsible(index,False)
        self.splitter.setStretchFactor(1,4)
        self.splitter.setSizes([165,605,250,260])
        self.depth_toggle=secondary("Hide depth",self._toggle_depth)
        self.depth_toggle.setParent(self)
        self.depth_toggle.hide()
        self.ticket_toggle=secondary("Hide ticket",lambda:self._toggle_panel(self.ticket,self.ticket_toggle,"ticket"))
        self.ticket_toggle.setParent(self)
        self.ticket_toggle.hide()
        self.activity=QtWidgets.QTabWidget()
        self.activity.setAccessibleName("Account and bot activity")
        self.bot_activity=BotActivity(self,controller)
        self.activity.addTab(self.bot_activity,"Bot activity")
        self._activity_pages={}
        from src.modules.frames.offers import Offers
        from src.modules.frames.order_history import OrdersHistory
        from src.modules.frames.assets_frame import AssetsFrame
        for title, cls in (("My open offers",Offers),("My trade history",OrdersHistory),("Wallet assets",AssetsFrame)):
            if hasattr(self.bot,"records"):
                index=self.activity.addTab(QtWidgets.QWidget(),title)
                self._activity_pages[index]=cls
        self.activity.currentChanged.connect(self._activity_changed)
        self.dock=QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        layout.addWidget(self.splitter,1)
        self.dock.addWidget(self.scroll)
        self.dock.addWidget(self.activity)
        self.dock.setCollapsible(0,False)
        self.dock.setCollapsible(1,False)
        self.dock.setStretchFactor(0,3)
        self.dock.setStretchFactor(1,1)
        self.dock.setSizes([680,170])
        self.activity.setMinimumHeight(155)
        self.activity.setUsesScrollButtons(True)
        self.activity.setDocumentMode(True)
        self.activity.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Ignored)
        self.dock_toggle=secondary("Hide activity",lambda:self._toggle_panel(self.activity,self.dock_toggle,"activity"))
        self.dock_toggle.setParent(self)
        self.dock_toggle.hide()
        outer.addWidget(self.dock,1)
        self.notebook.currentChanged.connect(self._active_market)
        self.status_label=label("Select an issuer-qualified market","workspaceStatus")
        layout.addWidget(self.status_label)
        saved_deck=self.preferences.get("charts")
        saved_selection=self.preferences.pair("desk_selection")
        for row in saved_deck or ():
            pair=exact_pair(*row["pair"])
            if pair not in self._custom_pairs:
                self._custom_pairs.append(pair)
        if saved_selection and saved_selection not in self._custom_pairs:
            self._custom_pairs.append(saved_selection)
        self.load_assets_from_smartbot()
        self.assets_combobox1.currentIndexChanged.connect(self._load_quotes)
        self.assets_combobox2.currentIndexChanged.connect(self._save_selection)
        if saved_deck is None:
            self.add_chart()
        else:
            # A user may drag a derived chart ahead of its source tab. Restore
            # the source(s) first, then reinstate the exact saved visual order.
            for row in sorted(saved_deck,key=lambda r:r["kind"]!="candle"):
                self._add_chart(exact_pair(*row["pair"]),row["kind"])
            for index,row in enumerate(saved_deck):
                key=pair_key(exact_pair(*row["pair"]))
                for current in range(index,self.notebook.count()):
                    tab=self.notebook.widget(current)
                    if tab.pair_key==key and tab.kind==row["kind"]:
                        self.notebook.tabBar().moveTab(current,index)
                        break
        active=self.preferences.get("active_chart")
        if active:
            for i in range(self.notebook.count()):
                tab=self.notebook.widget(i)
                if tab.kind==active["kind"] and list(pair_text(tab.pair))==active["pair"]:
                    self.notebook.setCurrentIndex(i)
                    break
        if saved_selection:
            self._select_pair(saved_selection)
        self._active_market()
        self._preset(self.preferences.get("desk_preset","desk"))
        self.market_flow.setCurrentIndex(self.preferences.get("market_flow_tab",0))
        visibility=self.preferences.get("desk_panels")
        if visibility:
            self._restore_panels(visibility)
        activity=self.preferences.get("activity")
        if activity=="Recent market trades":
            self.market_flow.setCurrentIndex(1)
        if activity:
            for i in range(self.activity.count()):
                if self.activity.tabText(i)==activity:
                    self.activity.setCurrentIndex(i)
                    break
        self._set_panel_order(self.preferences.get("desk_panel_order",list(DEFAULT_PANEL_ORDER)))
        sizes=self.preferences.get("splitter")
        if sizes:
            self.splitter.setSizes(sizes)
        sizes=self.preferences.get("dock")
        if sizes:
            self.dock.setSizes(sizes)
        self.splitter.splitterMoved.connect(self._save_layout)
        self.dock.splitterMoved.connect(self._save_layout)
        self._compact=bool(visibility)
        self._create_panel_controls()
        self._restoring=False
        self._catalog_signature=tuple(pair_key(pair) for pair in self.bot._create_trading_pairs())
        self.catalog_timer=QtCore.QTimer(self)
        self.catalog_timer.timeout.connect(self._refresh_catalog)
        self.catalog_timer.start(3000)
        self._first_reveal=True
        self._schedule_fit()

    def _can_save(self):
        return (not self._restoring and not self._loading_catalog
                and self.controller.bot is self.bot
                and (self.controller.network,self.controller.account_id)==(self.preferences.network,self.preferences.account))

    def _select_pair(self,pair):
        base,quote=pair
        for i in range(self.assets_combobox1.count()):
            if self.assets_combobox1.itemData(i)==base:
                self.assets_combobox1.setCurrentIndex(i)
                break
        for i in range(self.assets_combobox2.count()):
            if self.assets_combobox2.itemData(i)==quote:
                self.assets_combobox2.setCurrentIndex(i)
                break

    def _save_selection(self,*_):
        if not self._can_save():
            return
        a,b=self.assets_combobox1.currentData(),self.assets_combobox2.currentData()
        if a is not None and b is not None and a!=b:
            self.preferences.set("desk_selection",list(pair_text((a,b))))

    def _save_charts(self):
        if not self._can_save():
            return
        rows=[{"pair":list(pair_text(self.notebook.widget(i).pair)),"kind":self.notebook.widget(i).kind}
              for i in range(self.notebook.count())]
        self.preferences.set("charts",rows)
        tab=self.notebook.currentWidget()
        if tab is not None:
            self.preferences.set("active_chart",{"pair":list(pair_text(tab.pair)),"kind":tab.kind})

    def _panel_list(self):
        return ((self.markets,self.markets_toggle,"markets"),(self.market_flow,self.depth_toggle,"depth"),
                (self.ticket,self.ticket_toggle,"ticket"),(self.activity,self.dock_toggle,"activity"))

    def _all_panels(self):
        return (*self._panel_list(),(self.notebook,self.chart_toggle,"notebook"))

    def _panel_order(self):
        names={widget:name for widget,_,name in self._all_panels() if name!="activity"}
        names.update({entry[3]:name for name,entry in self._floating.items() if name!="activity"})
        return [names[self.splitter.widget(i)] for i in range(self.splitter.count())]

    def _set_panel_order(self,order):
        widgets={name:widget for widget,_,name in self._all_panels() if name!="activity"}
        for index,name in enumerate(order):
            self.splitter.insertWidget(index,widgets[name])
            self.splitter.setCollapsible(index,False)
            self.splitter.setStretchFactor(index,4 if name=="notebook" else 0)

    def _move_panel(self,name,offset):
        if self._floating or not self._can_save() or name=="activity":
            return
        order=self._panel_order()
        index=order.index(name)
        target=index+offset
        if not 0<=target<len(order):
            return
        sizes=dict(zip(order,self.splitter.sizes()))
        order[index],order[target]=order[target],order[index]
        self._set_panel_order(order)
        self.splitter.setSizes([sizes[n] for n in order])
        self._save_layout()
        self._schedule_fit()

    def _restore_panels(self,visibility):
        for panel,button,name in self._panel_list():
            panel.setVisible(visibility[name])
            button.setText(("Hide " if visibility[name] else "Show ")+name)
        self.notebook.setVisible(visibility["notebook"])
        self.scroll.setVisible(visibility["scroll"])

    def _save_layout(self,*_):
        if not self._can_save() or self._applying_preset or self._floating:
            return
        panels={name:not widget.isHidden() for widget,_,name in self._panel_list()}
        panels.update(notebook=not self.notebook.isHidden(),scroll=not self.scroll.isHidden())
        self.preferences.set("desk_panels",panels)
        self.preferences.set("desk_preset",self._preset_mode)
        self.preferences.set("desk_panel_order",self._panel_order())
        self.preferences.set("splitter",self.splitter.sizes())
        self.preferences.set("dock",self.dock.sizes())
        self._sync_panel_actions()

    def eventFilter(self,watched,event):
        if hasattr(self,"_fit_pending") and ((watched is self.content and event.type()==QtCore.QEvent.Type.LayoutRequest)
                or (watched is self.scroll.viewport() and event.type()==QtCore.QEvent.Type.Resize)):
            self._schedule_fit()
        return super().eventFilter(watched,event)

    def _schedule_fit(self):
        if not self._fit_pending:
            self._fit_pending=True
            QtCore.QTimer.singleShot(0,self._fit_content)

    def _fit_content(self):
        self._fit_pending=False
        self.ticket.protect_controls()
        self.ticket.layout().activate()
        self.content.layout().activate()
        size=(self.scroll.viewport().size().expandedTo(self.content.minimumSizeHint())
              .expandedTo(self.content.minimumSize()))
        if self.content.size()!=size:
            self.content.resize(size)
        if getattr(self,"_first_reveal",False) and self.scroll.isVisible() and self.scroll.viewport().height()>100:
            self._first_reveal=False
            QtCore.QTimer.singleShot(0,self._reveal_desk)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"_compact") and event.size().width()<1080 and not self._compact:
            self._compact=True
            # Only the optional watchlist collapses initially. The order book
            # is never silently hidden at narrower desktop widths.
            if "markets" not in self._floating:
                self.markets.hide()
                self.markets_toggle.setText("Show markets")
            self._sync_panel_actions()

    def _toggle_panel(self,panel,button,name):
        show=panel.isHidden()
        if name in self._floating:
            return
        if show and panel is not self.activity and self.scroll.isHidden():
            self.scroll.show()
        if panel is self.activity and not show and self.scroll.isHidden():
            self._preset("desk")
            return
        panel.setVisible(show)
        button.setText(("Hide " if show else "Show ")+name)
        if show and panel is self.activity:
            self.activity.setFocus()
        self._save_layout()
        self._schedule_fit()

    def _create_panel_controls(self):
        menu=QtWidgets.QMenu(self.panel_menu)
        self.panel_menu.setMenu(menu)
        self._panel_actions={}
        for widget,button,name in self._all_panels():
            title=DESK_PANELS[name]
            action=menu.addAction(title)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked,b=button:b.click())
            self._panel_actions[name]=action
        menu.addSeparator()
        self._float_actions={}
        for name,title in DESK_PANELS.items():
            action=menu.addAction("Float "+title)
            action.triggered.connect(lambda _checked,n=name:self._toggle_floating(n))
            self._float_actions[name]=(action,title)
        menu.addAction("Float / dock active chart",self._toggle_active_chart)
        menu.addSeparator()
        arrange=menu.addMenu("Move docked panels")
        self._move_actions={}
        for name in DEFAULT_PANEL_ORDER:
            group=arrange.addMenu(DESK_PANELS[name])
            for offset,direction in ((-1,"left"),(1,"right")):
                action=group.addAction("Move "+direction)
                action.triggered.connect(lambda _checked,n=name,o=offset:self._move_panel(n,o))
                self._move_actions[name,offset]=action
        menu.addAction("Reset panel layout",self._reset_panel_layout)
        self._sync_panel_actions()
        self.shortcuts=[]
        for sequence,callback in (
                ("Alt+1",lambda:self._preset("desk")),
                ("Alt+2",lambda:self._preset("chart")),
                ("Alt+3",lambda:self._preset("flow")),
                ("Alt+4",lambda:self._preset("activity")),
                ("Ctrl+F",self._focus_markets),
                ("Alt+B",lambda:self._focus_flow(0)),
                ("Alt+T",lambda:self._focus_flow(1))):
            shortcut=QtGui.QShortcut(QtGui.QKeySequence(sequence),self)
            shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)
        self.panel_menu.setToolTip("Alt+1–4: layouts · Ctrl+F: markets · Alt+B: order book · Alt+T: recent trades")

    def _sync_panel_actions(self):
        for widget,_,name in self._all_panels():
            action=getattr(self,"_panel_actions",{}).get(name)
            if action is not None:
                action.setChecked(name in self._floating or not widget.isHidden())
                action.setEnabled(name not in self._floating)
        for name,(action,title) in getattr(self,"_float_actions",{}).items():
            action.setText(("Dock " if name in self._floating else "Float ")+title)
        order=self._panel_order()
        for (name,offset),action in getattr(self,"_move_actions",{}).items():
            action.setEnabled(not self._floating and 0<=order.index(name)+offset<len(order))

    def _floating_geometry(self,name):
        saved=self.preferences.get("float_"+name+"_geometry")
        default_size={"notebook":(900,650),"chart":(900,650),"activity":(820,380),"ticket":(380,700)}.get(name,(440,600))
        fallback=QtCore.QRect(self.mapToGlobal(QtCore.QPoint(40,40)),QtCore.QSize(*default_size))
        wanted=QtCore.QRect(*saved) if saved else fallback
        screens=QtGui.QGuiApplication.screens()
        if not screens:
            return fallback
        # Prefer the saved monitor if still connected, otherwise use the current
        # app monitor and clamp every edge into available desktop coordinates.
        screen=next((s for s in screens if s.availableGeometry().contains(wanted.center())),None)
        screen=screen or self.screen() or screens[0]
        area=screen.availableGeometry()
        width=min(max(280,wanted.width()),area.width())
        height=min(max(260,wanted.height()),area.height())
        x=max(area.left(),min(wanted.x(),area.right()-width+1))
        y=max(area.top(),min(wanted.y(),area.bottom()-height+1))
        return QtCore.QRect(x,y,width,height)

    def _toggle_floating(self,name):
        if name in self._floating:
            self._dock_panel(name)
            return
        if name not in DESK_PANELS or not self._can_save():
            return
        if self.scroll.isHidden():
            self._preset("desk")
        widget,button=next((w,b) for w,b,n in self._all_panels() if name==n)
        splitter=self.dock if name=="activity" else self.splitter
        if widget.isHidden():
            button.click()
        index=splitter.indexOf(widget)
        if index<0:
            return
        if not self._floating:
            self._float_sizes=(self.splitter.sizes(),self.dock.sizes())
        placeholder=QtWidgets.QWidget(self)
        splitter.replaceWidget(index,placeholder)
        placeholder.hide()
        dialog=QtWidgets.QDialog(self,QtCore.Qt.WindowType.Window)
        dialog.setObjectName("dexFloating")
        dialog.setWindowTitle("StellarBot · "+DESK_PANELS[name]+" · "+self.controller.network.upper())
        dialog.setAccessibleName(dialog.windowTitle())
        dialog.setStyleSheet(self.styleSheet())
        layout=QVBoxLayout(dialog)
        layout.setContentsMargins(4,4,4,4)
        max_width=widget.maximumWidth()
        widget.setMaximumWidth(16777215)
        # A floating ticket can be shorter than its form. Scroll instead of
        # clipping financial controls. Reparent the original widget, never clone it.
        area=QtWidgets.QScrollArea(dialog)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(widget)
        layout.addWidget(area,1)
        dock_button=secondary("Dock panel",lambda:self._dock_panel(name))
        layout.addWidget(dock_button)
        dialog.panel_scroll=area
        self._floating[name]=(dialog,widget,button,placeholder,max_width)
        button.setEnabled(False)
        dialog.finished.connect(lambda _result:self._dock_panel(name))
        dialog.setGeometry(self._floating_geometry(name))
        widget.show()
        dialog.show()
        self._sync_panel_actions()
        self._schedule_fit()

    def _dock_panel(self,name):
        entry=self._floating.pop(name,None)
        if entry is None:
            return
        dialog,widget,button,placeholder,max_width=entry
        geometry=dialog.geometry()
        if self._can_save():
            self.preferences.set("float_"+name+"_geometry",list(geometry.getRect()))
        splitter=self.dock if name=="activity" else self.splitter
        index=splitter.indexOf(placeholder)
        dialog.panel_scroll.takeWidget()
        widget.setMaximumWidth(max_width)
        if index>=0:
            splitter.replaceWidget(index,widget)
            widget.show()
        else:
            # The parent desk has been retired; do not leave a live child window.
            widget.setParent(self)
            widget.hide()
        placeholder.deleteLater()
        button.setEnabled(True)
        dialog.hide()
        dialog.deleteLater()
        if not self._floating and self._float_sizes:
            horizontal,vertical=self._float_sizes
            self.splitter.setSizes(horizontal)
            self.dock.setSizes(vertical)
            self._float_sizes=None
        self._sync_panel_actions()
        self._save_layout()
        self._schedule_fit()

    def _chart_tab_menu(self,point):
        index=self.notebook.tabBar().tabAt(point)
        tab=self.notebook.widget(index)
        if tab is None:
            return
        menu=QtWidgets.QMenu(self.notebook)
        menu.addAction("Dock chart" if tab in self._floating_charts else "Float chart",
                       lambda:self._toggle_chart_window(tab))
        menu.exec(self.notebook.tabBar().mapToGlobal(point))
        menu.deleteLater()

    def _toggle_active_chart(self):
        tab=self.notebook.currentWidget()
        if tab is not None:
            self._toggle_chart_window(tab)

    def _toggle_chart_window(self,tab):
        if tab in self._floating_charts:
            self._dock_chart(tab)
            return
        if not self._can_save() or self.notebook.indexOf(tab)<0:
            return
        chart=tab.chart_widget
        body=tab.layout()
        body.removeWidget(chart)
        placeholder=QtWidgets.QWidget(tab)
        notice=QVBoxLayout(placeholder)
        notice.addStretch()
        notice.addWidget(label("This chart is open in a separate window.","workspaceChip"))
        dialog=QtWidgets.QDialog(self,QtCore.Qt.WindowType.Window)
        dialog.setObjectName("dexFloating")
        title=self.notebook.tabText(self.notebook.indexOf(tab))
        dialog.setWindowTitle(f"StellarBot · {title} · {self.controller.network.upper()}")
        dialog.setAccessibleName(dialog.windowTitle())
        dialog.setStyleSheet(self.styleSheet())
        notice.addWidget(secondary("Show chart window",lambda:(dialog.show(),dialog.raise_(),dialog.activateWindow())))
        notice.addWidget(secondary("Dock chart",lambda:self._dock_chart(tab)))
        notice.addStretch()
        body.addWidget(placeholder)
        layout=QVBoxLayout(dialog)
        layout.setContentsMargins(4,4,4,4)
        area=QtWidgets.QScrollArea(dialog)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(chart)
        layout.addWidget(area,1)
        controls=QHBoxLayout()
        # Floating charts must not silently change the active trading pair.
        controls.addWidget(secondary("Use market in order ticket",lambda:self._select_floating_market(tab)))
        controls.addStretch()
        controls.addWidget(secondary("Dock chart",lambda:self._dock_chart(tab)))
        layout.addLayout(controls)
        self._floating_charts[tab]=(dialog,area,placeholder)
        dialog.finished.connect(lambda _result:self._dock_chart(tab))
        dialog.setGeometry(self._floating_geometry("chart"))
        chart.show()
        dialog.show()
        self._schedule_fit()

    def _select_floating_market(self,tab):
        if self._can_save() and self.notebook.indexOf(tab)>=0:
            self.notebook.setCurrentWidget(tab)
            if self.ticket.isHidden():
                self.ticket_toggle.click()
            if "ticket" in self._floating:
                dialog=self._floating["ticket"][0]
                dialog.raise_()
                dialog.activateWindow()
            else:
                self.scroll.show()
                self.scroll.ensureWidgetVisible(self.ticket)

    def _dock_chart(self,tab):
        entry=self._floating_charts.pop(tab,None)
        if entry is None:
            return
        dialog,area,placeholder=entry
        if self._can_save():
            self.preferences.set("float_chart_geometry",list(dialog.geometry().getRect()))
        chart=area.takeWidget()
        tab.layout().removeWidget(placeholder)
        placeholder.deleteLater()
        tab.layout().addWidget(chart)
        chart.show()
        dialog.hide()
        dialog.deleteLater()
        self._schedule_fit()

    def _dock_all(self):
        for tab in tuple(self._floating_charts):
            self._dock_chart(tab)
        for name in tuple(self._floating):
            self._dock_panel(name)

    def hideEvent(self,event):
        # A switched/retired session must not keep a detached observation alive.
        self._dock_all()
        super().hideEvent(event)

    def _focus_markets(self):
        if self.scroll.isHidden():
            self._preset("desk")
        if self.markets.isHidden():
            self.markets_toggle.click()
        if "markets" in self._floating:
            dialog=self._floating["markets"][0]
            dialog.raise_()
            dialog.activateWindow()
        self.markets.search.setFocus()
        if "markets" not in self._floating:
            self.scroll.ensureWidgetVisible(self.markets.search)

    def _focus_flow(self,index):
        if self.scroll.isHidden():
            self._preset("flow")
        if self.market_flow.isHidden():
            self._toggle_depth()
        self.market_flow.setCurrentIndex(index)
        if "depth" in self._floating:
            dialog=self._floating["depth"][0]
            dialog.raise_()
            dialog.activateWindow()
        self.market_flow.setFocus()
        if "depth" not in self._floating:
            self.scroll.ensureWidgetVisible(self.market_flow)

    def _flow_changed(self,index):
        if self._can_save():
            self.preferences.set("market_flow_tab",index)

    def _show_wallet_assets(self):
        self._preset("activity")
        for index in range(self.activity.count()):
            if self.activity.tabText(index) == "Wallet assets":
                self.activity.setCurrentIndex(index)
                return

    def _reset_panel_layout(self):
        self._dock_all()
        self._set_panel_order(DEFAULT_PANEL_ORDER)
        self._preset("desk")

    def _preset(self, mode):
        self._dock_all()
        self._preset_mode=mode
        self._applying_preset=True
        focus_activity=mode=="activity"
        self.scroll.setVisible(not focus_activity)
        if focus_activity:
            self.activity.show()
            self.dock_toggle.setText("Hide activity")
        else:
            self.notebook.setVisible(mode!="flow")
            if mode=="flow":
                self.market_flow.setCurrentIndex(0)
            for widget,button,name,visible in (
                    (self.markets,self.markets_toggle,"markets",mode=="desk"),
                    (self.market_flow,self.depth_toggle,"depth",mode!="chart"),
                    (self.ticket,self.ticket_toggle,"ticket",mode!="chart"),
                    (self.activity,self.dock_toggle,"activity",mode=="desk")):
                if widget.isHidden() == visible:
                    if widget is self.market_flow:
                        self._toggle_depth()
                    else:
                        self._toggle_panel(widget,button,name)
            widths=dict(zip(DEFAULT_PANEL_ORDER,[150,710,220,250] if mode=="desk" else [0,0,520,350] if mode=="flow" else [0,900,0,0]))
            self.splitter.setSizes([widths[n] for n in self._panel_order()])
            self.dock.setSizes([680,170])
            self.scroll.horizontalScrollBar().setValue(0)
            self.scroll.verticalScrollBar().setValue(0)
            if mode=="flow":
                QtCore.QTimer.singleShot(0,self._reveal_depth)
            elif mode in ("desk","chart"):
                QtCore.QTimer.singleShot(0,self._reveal_desk)
        for button, name in ((self.desk_preset,"desk"),(self.chart_preset,"chart"),
                             (self.flow_preset,"flow"),(self.activity_preset,"activity")):
            button.setProperty("dexPreset",mode==name)
            button.style().unpolish(button)
            button.style().polish(button)
        self._applying_preset=False
        self._save_layout()
        self._schedule_fit()

    def _reveal_desk(self):
        if ("notebook" not in self._floating and self.scroll.isVisible() and self.notebook.isVisible()
                and self.scroll.viewport().height()<600):
            self.scroll.verticalScrollBar().setValue(self.splitter.mapTo(self.content,QtCore.QPoint(0,0)).y())

    def _reveal_depth(self):
        if "depth" not in self._floating and not self.scroll.isHidden() and not self.market_flow.isHidden() and self.notebook.isHidden():
            self._fit_content()
            self.scroll.verticalScrollBar().setValue(self.market_flow.mapTo(self.content,QtCore.QPoint(0,0)).y())

    def _book_summary_changed(self):
        state=self.depth.status_label.property("state")
        if state=="ready":
            self.book_summary.setText(f"{self.depth.bid_label.text()} / {self.depth.ask_label.text()}")
        elif state=="loading":
            self.book_summary.setText("Book: refreshing")
        else:
            self.book_summary.setText("Book: unavailable / stale")
        self.book_summary.setToolTip(self.depth.status_label.text())

    def _refresh_catalog(self):
        if not self.isVisible() or self.controller.bot is not self.bot:
            return
        # Account assets can arrive after the terminal opens. Never require a
        # logout or clear the active chart/ticket just to discover a trustline.
        pairs=tuple(self.bot._create_trading_pairs())
        signature=tuple(pair_key(pair) for pair in pairs)
        if signature!=self._catalog_signature:
            self._catalog_signature=signature
            self.load_assets_from_smartbot()
            if self.notebook.count()==0:
                self.add_chart()

    def _activity_changed(self,index):
        if index==0:
            self.bot_activity.refresh()
        elif index in self._activity_pages:
            cls=self._activity_pages.pop(index)
            container=self.activity.widget(index)
            inner=QVBoxLayout(container)
            inner.setContentsMargins(0,0,0,0)
            frame=cls(container,self.controller)
            frame.layout_body.setContentsMargins(6,5,6,5)
            frame.layout_body.setSpacing(3)
            # The tab is the title. Hide only redundant page heading; preserve
            # the operational toolbar, status, filters and original table.
            heading=frame.layout_body.itemAt(0).layout()
            if heading is not None:
                descriptions=[]
                for i in range(heading.count()):
                    widget=heading.itemAt(i).widget()
                    if widget is not None:
                        descriptions.append(widget.text())
                        widget.hide()
                frame.setToolTip("\n".join(descriptions))
            frame.table.setMinimumHeight(110)
            frame.table.verticalHeader().setDefaultSectionSize(24)
            frame.table.horizontalHeader().setMinimumSectionSize(70)
            frame.table.horizontalHeader().setStyleSheet("QHeaderView::section { padding:3px; }")
            page_scroll=QtWidgets.QScrollArea(container)
            page_scroll.setWidgetResizable(True)
            page_scroll.setFrameShape(QFrame.NoFrame)
            page_scroll.setWidget(frame)
            inner.addWidget(page_scroll)
        # A tab change must expose real rows and controls, not just its heading.
        if self._can_save():
            self.preferences.set("activity",self.activity.tabText(index))

    def _analysis(self):
        from src.modules.frames.market_intelligence_dialog import MarketIntelligenceDialog
        dialog=MarketIntelligenceDialog(self,self.controller,self._pairs)
        tab=self.notebook.currentWidget()
        if tab is not None:
            from stellarbot_app.market_watchlist import pair_text
            base,quote=pair_text(tab.pair)
            dialog.base.setText(base)
            dialog.quote.setText(quote)
        dialog.exec()
        dialog.deleteLater()

    def _reverse(self):
        tab=self.notebook.currentWidget()
        if tab is not None:
            self.open_market(tuple(reversed(tab.pair)))

    def _watchlist(self):
        from src.modules.frames.market_watchlist_dialog import MarketWatchlistDialog
        dialog=MarketWatchlistDialog(self,self.controller,self._pairs)
        if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted and dialog.chosen_market:
            self.open_market(dialog.chosen_market)
        self.markets.render()
        dialog.deleteLater()

    def open_market(self,pair):
        if self.controller.bot is not self.bot:
            return
        if pair_key(pair) not in self._pair_labels:
            self._custom_pairs.append(pair)
            self.load_assets_from_smartbot()
        self._select_pair(pair)
        self._save_selection()
        self._add_chart(pair,"candle")

    def _toggle_depth(self):
        if "depth" in self._floating:
            return
        hidden=self.market_flow.isHidden()
        if hidden and self.scroll.isHidden():
            self.scroll.show()
        self.market_flow.setVisible(hidden)
        self.depth_toggle.setText("Hide depth" if hidden else "Show depth")
        if hidden and self.market_flow.currentIndex()==0:
            self.depth._fetch_orderbook()
        self._save_layout()
        self._schedule_fit()

    def _active_market(self,*_):
        tab=self.notebook.currentWidget()
        pair=tab.pair if tab is not None else None
        self.depth.set_market(pair)
        self.ticket.set_market(pair)
        self.markets.set_market(pair)
        self.recent.set_market(pair)
        self.market_metric.setText(self._pair_labels.get(pair_key(pair),pair_label(pair)) if pair else "Market —")
        self.market_metric.setToolTip(pair_tooltip(pair) if pair else "")
        self._update_metrics()
        self._save_charts()

    def _update_metrics(self):
        tab=self.notebook.currentWidget()
        evidence=self._evidence.get(tab.pair_key) if tab is not None else None
        self.close_metric.setText("Last completed close —")
        self.change_metric.setText("Window change —")
        self.markets.market_summary.setText(self.market_metric.text()+"\nNo completed price window")
        if evidence is not None and not evidence.empty:
            first=float(evidence["Open"].iloc[0])
            last=float(evidence["Close"].iloc[-1])
            if first>0:
                self.close_metric.setText(f"Last completed close {last:.8g}")
                self.change_metric.setText(f"{len(evidence)} candles · {(last/first-1)*100:+.2f}%")
                bounds=(f"High {evidence['High'].max():.8g} · Low {evidence['Low'].min():.8g}\n"
                        if {"High","Low"}<=set(evidence.columns) else "")
                self.markets.market_summary.setText(
                    f"{self.market_metric.text()} · {(last/first-1)*100:+.2f}%\n"
                    +bounds+"Completed candles only")

    def load_assets_from_smartbot(self):
        self._loading_catalog=True
        previous_base=self.assets_combobox1.currentData()
        previous_quote=self.assets_combobox2.currentData()
        self.assets_combobox1.blockSignals(True)
        self.assets_combobox1.clear()
        self._pairs=terminal_pairs(tuple(self.bot._create_trading_pairs())+tuple(self._custom_pairs))
        self._pair_labels=pair_labels(self._pairs)
        self.markets.set_catalog(self._pairs)
        bases={}
        for base,_ in self._pairs:
            bases.setdefault(base.code,[])
            if base not in bases[base.code]:
                bases[base.code].append(base)
        for code,assets in bases.items():
            for index,base in enumerate(assets,1):
                text=code if len(assets)==1 else f"{code} · {index}"
                self.assets_combobox1.addItem(text,base)
                self.assets_combobox1.setItemData(self.assets_combobox1.count()-1,base.issuer or "native XLM",QtCore.Qt.ItemDataRole.ToolTipRole)
        previous_index=self.assets_combobox1.findData(previous_base)
        if previous_index>=0:
            self.assets_combobox1.setCurrentIndex(previous_index)
        self.assets_combobox1.blockSignals(False)
        self._load_quotes()
        previous_index=self.assets_combobox2.findData(previous_quote)
        if previous_index>=0:
            self.assets_combobox2.setCurrentIndex(previous_index)
        self._loading_catalog=False
        self._save_selection()

    def _load_quotes(self,*_):
        self.assets_combobox2.clear()
        selected=self.assets_combobox1.currentData()
        for pair in self._pairs:
            base,quote=pair
            if base!=selected:
                continue
            display=self._pair_labels[pair_key(pair)].split('/',1)[1]
            self.assets_combobox2.addItem(display,quote)
            self.assets_combobox2.setItemData(self.assets_combobox2.count()-1,pair_tooltip(pair),QtCore.Qt.ItemDataRole.ToolTipRole)

    @staticmethod
    def key(pair):
        return pair_key(pair)

    def add_chart(self):
        base,quote=self.assets_combobox1.currentData(),self.assets_combobox2.currentData()
        if base is None or quote is None:
            status_message(self.status_label,"No exact market selected.","idle")
            return
        self._add_chart((base,quote),self.chart_type)

    def _add_chart(self,pair,kind):
        key=self.key(pair)
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.pair_key==key and tab.kind==kind:
                self.notebook.setCurrentIndex(i)
                return
        if kind=="candle" and sum(self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count()))>=4:
            status_message(self.status_label,"Close a source chart before adding a fifth market.","unavailable")
            return
        if self.notebook.count()>=8:
            status_message(self.status_label,"Close a chart before adding another (maximum 8).","unavailable")
            return
        # A single candle source per pair feeds all derived chart types.
        if kind!="candle" and not any(self.notebook.widget(i).pair_key==key and self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count())):
            self._add_chart(pair,"candle")
            if not any(self.notebook.widget(i).pair_key==key and self.notebook.widget(i).kind=="candle" for i in range(self.notebook.count())) or self.notebook.count()>=8:
                return
        tab=QtWidgets.QWidget()
        body=QVBoxLayout(tab)
        body.setContentsMargins(0,0,0,0)
        tab.pair_key,tab.kind,tab.pair=key,kind,pair
        cls=self.available_charts[kind]
        if kind=="candle":
            view=cls(tab,self.controller,pair=pair,embedded_ticket=True)
            view.data_ready.connect(lambda frame,k=key:self._update_evidence(k,frame))
        else:
            evidence=self._evidence.get(key,pd.DataFrame(columns=["Date","Open","High","Low","Close","Volume"]))
            view=cls(tab,self.controller,evidence.copy())
        tab.chart_widget=view
        body.addWidget(view)
        market=self._pair_labels.get(key,pair_label(pair))
        view.canvas.market=market
        view.canvas.setToolTip(pair_tooltip(pair))
        self.notebook.addTab(tab,f"{market} · {kind}")
        self.notebook.setTabToolTip(self.notebook.indexOf(tab),pair_tooltip(pair))
        self.notebook.setCurrentWidget(tab)
        self._save_charts()
        status_message(self.status_label,"Exact-pair chart selected · awaiting or displaying completed candle evidence.","idle")

    def _update_evidence(self,key,frame):
        evidence=frame.reset_index().rename(columns={"open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
        if evidence.empty:
            evidence=pd.DataFrame(columns=["Date","Open","High","Low","Close","Volume"])
        self._evidence[key]=evidence
        self._update_metrics()
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.pair_key==key and tab.kind!="candle":
                tab.chart_widget.df=evidence.copy()
                tab.chart_widget.refresh_chart()

    def update_chart_type(self,kind=None):
        self.chart_type=kind or self.chart_type_combobox.currentText()
        if self._can_save():
            self.preferences.set("chart_type",self.chart_type)

    def remove_chart(self):
        self.remove_chart_index(self.notebook.currentIndex())

    def remove_chart_index(self,i):
        if i<0:return
        tab=self.notebook.widget(i)
        if tab.kind=="candle":
            dependents=[j for j in range(self.notebook.count()) if j!=i and self.notebook.widget(j).pair_key==tab.pair_key]
            if dependents:
                status_message(self.status_label,"Close derived charts before their source candle chart.","unavailable")
                return
        self._dock_chart(tab)
        self.notebook.removeTab(i)
        tab.deleteLater()
        self._save_charts()

    def sync_all_charts(self):
        for i in range(self.notebook.count()):
            tab=self.notebook.widget(i)
            if tab.kind=="candle":
                tab.chart_widget._refresh_data()
        status_message(self.status_label,"Refreshing source candle observations…","loading")

