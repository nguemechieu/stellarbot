"""Explicit, read-only historical data acquisition CLI."""
import argparse
import json
from pathlib import Path

from stellarbot_app.market_data import acquire_history, asset_argument, write_new_bytes
from stellarbot_app.research import ResearchError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only Stellar Horizon candle acquisition")
    parser.add_argument("--network", choices=("testnet", "mainnet"), default="testnet")
    parser.add_argument("--base", required=True, help="XLM or CODE:PUBLIC_ISSUER")
    parser.add_argument("--quote", required=True, help="XLM or CODE:PUBLIC_ISSUER")
    parser.add_argument("--interval", required=True, type=int, help="seconds")
    parser.add_argument("--start", required=True, type=int, help="first candle open, Unix seconds")
    parser.add_argument("--end", required=True, type=int, help="exclusive cutoff, Unix seconds")
    parser.add_argument("--output", required=True, help="new local JSON dataset file")
    parser.add_argument("--receipt", help="optional new local coverage receipt JSON")
    args = parser.parse_args(argv)
    try:
        output = Path(args.output)
        receipt_path = Path(args.receipt) if args.receipt else None
        if output.exists() or (receipt_path is not None and
                (receipt_path.exists() or output.resolve() == receipt_path.resolve())):
            raise ResearchError("Choose distinct, new output filenames.")
        result = acquire_history(args.network, asset_argument(args.base), asset_argument(args.quote),
                                 args.interval, args.start, args.end)
        report = dict(result.receipt)
        if result.dataset is not None:
            try:
                write_new_bytes(output, result.dataset)
            except ResearchError as exc:
                report["output_status"] = "save_failed"
                report["output_error"] = str(exc)
            else:
                report["output_status"] = "saved"
        payload = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
        if receipt_path:
            try:
                write_new_bytes(receipt_path, payload)
            except ResearchError as exc:
                report["receipt_output_error"] = str(exc)
                payload = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
                print(payload.decode(), end="")
                return 3
        print(payload.decode(), end="")
        return 0 if result.dataset is not None and report.get("output_status") == "saved" else 3
    except ResearchError as exc:
        parser.exit(2, f"Market data rejected: {exc}\n")
