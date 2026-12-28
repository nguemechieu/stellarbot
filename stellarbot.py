"""StellarBot supported desktop entrypoint."""
import argparse
import sys
from importlib.metadata import PackageNotFoundError, version


def main(argv=None):
    parser = argparse.ArgumentParser(description="StellarBot original desktop workspace; use stellarbot research --help for offline research")
    parser.add_argument("--version", action="store_true", help="show installed version")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--monitor", action="store_true", help="open the optional public-account monitor")
    mode.add_argument("--soroban-studio", action="store_true", help="open unsigned smart contract development without login")
    parser.add_argument("--smoke-test", action="store_true", help="open and close GUI without network")
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "research":
        return research_main(arguments[1:])
    if arguments and arguments[0] == "market-data":
        from stellarbot_app.market_data_cli import main as market_data_main
        return market_data_main(arguments[1:])
    args = parser.parse_args(arguments)
    if args.version:
        try:
            print(version("stellarbot"))
        except PackageNotFoundError:
            print("StellarBot source checkout")
        return 0
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([sys.argv[0]])
    if args.soroban_studio:
        from src.modules.frames.soroban_studio import SorobanStudio
        window = SorobanStudio()
        window.show()
        if args.smoke_test:
            QTimer.singleShot(100, window.close)
            QTimer.singleShot(120, app.quit)
        return app.exec()
    from src.modules.frames.legacy_app import StellarBot
    from stellarbot_app.watch_account import WatchAccountWindow
    window = WatchAccountWindow() if args.monitor else StellarBot(offline=args.smoke_test)
    window.show()
    if args.smoke_test:
        if not args.monitor:
            from datetime import datetime, timezone
            from decimal import Decimal
            from stellar_sdk import Keypair
            from stellarbot_app.public_account import AccountSnapshot, Balance
            account = Keypair.from_raw_ed25519_public_key(bytes([1]) * 32).public_key
            window.open_account(AccountSnapshot(account, "testnet", 1, datetime.now(timezone.utc),
                (Balance("XLM", "", Decimal("1"), None, "native"),)))
            # Offline installed-wheel regression: import and construct each
            # original workspace frame instead of only displaying Dashboard.
            from importlib import import_module
            from src.modules.frames.home import FRAME_MODULES
            home = window.current_frame
            for index, (module, name) in enumerate(FRAME_MODULES.values()):
                home.tab_widget.setCurrentIndex(index)
                app.processEvents()
                cls = getattr(import_module(f"src.modules.frames.{module}"), name)
                if home.tab_widget.widget(index).findChild(cls) is None:
                    raise RuntimeError(f"Installed workspace frame failed: {name}")
            home.tab_widget.setCurrentIndex(0)
        window.open_research()
        QTimer.singleShot(100, window.close)
        QTimer.singleShot(120, app.quit)
    return app.exec()



def research_main(argv):
    import json
    from stellarbot_app.research import ResearchConfig, ResearchError, read_dataset, run_research

    parser = argparse.ArgumentParser(description="Offline funded-spot paper research; no orders")
    parser.add_argument("--dataset", required=True, help="local issuer-qualified candle JSON")
    parser.add_argument("--as-of", type=int, required=True, help="Unix timestamp seconds")
    for name, value in ResearchConfig().__dict__.items():
        parser.add_argument("--" + name.replace("_", "-"), default=value)
    args = parser.parse_args(argv)
    try:
        config = ResearchConfig(**{name: getattr(args, name) for name in ResearchConfig().__dict__})
        result = run_research(read_dataset(args.dataset), args.as_of, config)
    except ResearchError as exc:
        parser.exit(2, f"Research rejected: {exc}\n")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


