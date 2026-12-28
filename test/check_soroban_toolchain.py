"""Explicit real-toolchain acceptance: local unsigned contract init/build/test.

This is an opt-in acceptance script, not a mocked pytest or on-chain operation.
Run with the official, independently verified Stellar CLI and Rust toolchain.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication
from src.modules.frames.soroban_studio import SorobanStudio


def run_step(app, studio, button, name, timeout=900):
    studio.trusted.setChecked(True)
    studio.buttons[button].click()
    deadline = time.monotonic() + timeout
    while studio.process.state() != QProcess.ProcessState.NotRunning:
        app.processEvents()
        if time.monotonic() > deadline:
            studio.process.kill()
            studio.process.waitForFinished(5000)
            raise RuntimeError(f"{name} timed out")
        time.sleep(0.05)
    app.processEvents()
    output = studio.output.toPlainText()
    if studio.status.text() != "Local command completed successfully.":
        raise RuntimeError(f"{name}: {studio.status.text()}\n{output[-4000:]}")
    print(f"{name}: PASS", flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stellar", required=True)
    parser.add_argument("--cargo", required=True)
    parser.add_argument("--workspace-parent", type=Path, default=None)
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    with tempfile.TemporaryDirectory(prefix="stellarbot-contract-", dir=args.workspace_parent) as folder:
        project = Path(folder).resolve()
        studio = SorobanStudio()
        studio.folder.setText(str(project))
        studio.stellar.setText(str(Path(args.stellar).resolve()))
        # Preserve cargo's symlink basename because rustup dispatches by name.
        studio.cargo.setText(str(Path(args.cargo).absolute()))
        studio.show()
        try:
            run_step(app, studio, 0, "create contract")
            if not (project / "Cargo.toml").is_file() or not list(project.rglob("lib.rs")):
                raise RuntimeError("CLI did not create actual Rust contract source")
            run_step(app, studio, 1, "compile WASM")
            wasm = [path for path in project.glob("target/wasm32v1-none/release/*.wasm")
                    if path.read_bytes().startswith(b"\x00asm\x01\x00\x00\x00")
                    and path.stat().st_size > 8]
            if not wasm:
                raise RuntimeError("No compiled WebAssembly contract found")
            for path in wasm:
                print(f"Verified Wasm: {path.name}, {path.stat().st_size} bytes, "
                      f"sha256={hashlib.sha256(path.read_bytes()).hexdigest()}", flush=True)
            output = run_step(app, studio, 2, "run unit tests")
            if not re.search(r"test result: ok\. [1-9]\d* passed", output):
                raise RuntimeError("Cargo did not report any passing contract unit tests")
            print("Actual local contract lifecycle passed; no signing or deployment.", flush=True)
        finally:
            studio.reject()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
