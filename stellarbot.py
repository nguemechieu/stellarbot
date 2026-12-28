"""StellarBot supported desktop entrypoint."""
import argparse
import sys
from importlib.metadata import PackageNotFoundError, version


def main(argv=None):
    parser = argparse.ArgumentParser(description="StellarBot read-only release candidate")
    parser.add_argument("--version", action="store_true", help="show installed version")
    parser.add_argument("--smoke-test", action="store_true", help="open and close GUI without network")
    args = parser.parse_args(argv)
    if args.version:
        try:
            print(version("stellarbot"))
        except PackageNotFoundError:
            print("StellarBot source checkout")
        return 0
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from stellarbot_app.watch_account import WatchAccountWindow

    app = QApplication.instance() or QApplication([sys.argv[0]])
    window = WatchAccountWindow()
    window.show()
    if args.smoke_test:
        QTimer.singleShot(100, window.close)
        QTimer.singleShot(120, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
