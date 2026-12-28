import os
from pathlib import Path
import sys
import time

import pytest
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication

from stellarbot_app.soroban_workspace import (
    ContractWorkspaceError, local_command, local_environment, find_tool,
)
from src.modules.frames.soroban_studio import SorobanStudio


@pytest.fixture
def studio():
    app = QApplication.instance() or QApplication([])
    dialog = SorobanStudio()
    yield app, dialog
    dialog.reject()
    app.processEvents()


def test_local_command_policy(tmp_path):
    stellar = tmp_path / ('stellar.exe' if os.name == 'nt' else 'stellar')
    cargo = tmp_path / ('cargo.exe' if os.name == 'nt' else 'cargo')
    for tool in (stellar, cargo):
        tool.touch()
        tool.chmod(0o700)
    project = tmp_path / 'project with spaces; no shell'
    project.mkdir()
    assert local_command('init', str(project), str(stellar), str(cargo)) == (
        str(stellar), ['contract', 'init', '.'], str(project))
    with pytest.raises(ContractWorkspaceError, match='Cargo.toml'):
        local_command('build', str(project), str(stellar), str(cargo))
    (project / 'Cargo.toml').touch()
    with pytest.raises(ContractWorkspaceError, match='empty'):
        local_command('init', str(project), str(stellar), str(cargo))
    assert local_command('build', str(project), str(stellar), str(cargo))[1] == ['contract', 'build']
    assert local_command('test', str(project), str(stellar), str(cargo))[1] == ['test']
    with pytest.raises(ContractWorkspaceError, match='Only local'):
        local_command('deploy', str(project), str(stellar), str(cargo))
    with pytest.raises(ContractWorkspaceError, match='Select an executable'):
        local_command('build', str(project), 'stellar', str(cargo))
    with pytest.raises(ContractWorkspaceError, match='existing'):
        local_command('test', 'relative', str(stellar), str(cargo))
    assert find_tool('definitely-not-a-tool-3fe4') == ''


def test_environment_excludes_credentials(monkeypatch):
    monkeypatch.setenv('STELLAR_SECRET_KEY', 'synthetic')
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic')
    monkeypatch.setenv('PATH', 'trusted-path')
    assert local_environment()['PATH'] == 'trusted-path'
    assert 'STELLAR_SECRET_KEY' not in local_environment()
    assert 'OPENAI_API_KEY' not in local_environment()


def test_gui_requires_explicit_trust_and_resets_on_edit(studio, tmp_path):
    _, dialog = studio
    dialog.folder.setText(str(tmp_path))
    dialog.buttons[0].click()
    assert 'trusted first' in dialog.status.text()
    dialog.trusted.setChecked(True)
    dialog.stellar.setText('changed')
    assert not dialog.trusted.isChecked()
    dialog.trusted.setChecked(True)
    dialog.buttons[0].click()
    assert 'Select an executable' in dialog.status.text()
    assert dialog.process.state() == QProcess.ProcessState.NotRunning


@pytest.mark.parametrize('exit_code', [0, 7])
def test_gui_runs_real_local_subprocess(studio, monkeypatch, tmp_path, exit_code):
    """Exercise actual QProcess with a harmless synthetic command at tool boundary."""
    app, dialog = studio
    script = "import os; print('synthetic compiler output'); assert 'STELLAR_SECRET_KEY' not in os.environ"
    monkeypatch.setenv('STELLAR_SECRET_KEY', 'synthetic')
    monkeypatch.setattr('src.modules.frames.soroban_studio.local_command',
                        lambda *_: (sys.executable, ['-c', script + f'; raise SystemExit({exit_code})'], str(tmp_path)))
    dialog.folder.setText(str(tmp_path))
    dialog.trusted.setChecked(True)
    dialog.buttons[1].click()
    deadline = time.monotonic() + 10
    while dialog.process.state() != QProcess.ProcessState.NotRunning and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    assert 'synthetic compiler output' in dialog.output.toPlainText()
    assert ('successfully' if exit_code == 0 else 'failed') in dialog.status.text()
    assert dialog.buttons[0].isEnabled()


def test_standalone_studio_smoke_without_account():
    import subprocess
    result = subprocess.run(
        [sys.executable, '-m', 'stellarbot', '--soroban-studio', '--smoke-test'],
        env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr


def test_cli_configuration_isolated_from_wallet_aliases(studio, monkeypatch, tmp_path):
    _, dialog = studio
    received = []
    monkeypatch.setattr('src.modules.frames.soroban_studio.local_command',
                        lambda *_: ('/trusted/stellar', ['contract', 'init', '.'], str(tmp_path)))
    monkeypatch.setattr(dialog.process, 'start', lambda program, args: received.append((program, args)))
    dialog.trusted.setChecked(True)
    dialog.buttons[0].click()
    program, args = received[0]
    assert program == '/trusted/stellar'
    assert args == ['--config-dir', dialog.config_dir.path(), 'contract', 'init', '.']
    assert Path(dialog.config_dir.path()).is_dir()
    assert Path(dialog.config_dir.path()) != Path.home()
    assert (Path(dialog.config_dir.path()) / "config.toml").read_text() == (
        "[settings]\ndotenv_parent_resolution = false\n"
    )
