"""Local, deliberately unsigned Soroban project tooling."""
from pathlib import Path
import os
import shutil


class ContractWorkspaceError(ValueError):
    pass


def tool_path(name: str, selected: str) -> str:
    """Use only an explicitly approved absolute path to a native executable."""
    path = Path(selected)
    if (not path.is_absolute() or path.name.lower() not in {name, name + ".exe"}
            or not path.is_file() or not os.access(path, os.X_OK)):
        raise ContractWorkspaceError(f"Select an executable {name} binary.")
    return str(path)


def find_tool(name: str) -> str:
    return shutil.which(name) or ""


def local_command(action: str, folder: str, stellar: str, cargo: str) -> tuple[str, list[str], str]:
    project = Path(folder)
    if not project.is_absolute() or not project.is_dir():
        raise ContractWorkspaceError("Choose an existing project folder.")
    if action == "init":
        if any(project.iterdir()):
            raise ContractWorkspaceError("Choose an empty folder for a new contract; no files will be overwritten.")
        return tool_path("stellar", stellar), ["contract", "init", "."], str(project)
    if action not in {"build", "test"}:
        raise ContractWorkspaceError("Only local project initialization, building and testing are supported.")
    if not (project / "Cargo.toml").is_file():
        raise ContractWorkspaceError("Choose a Soroban project containing Cargo.toml.")
    if action == "build":
        return tool_path("stellar", stellar), ["contract", "build"], str(project)
    return tool_path("cargo", cargo), ["test"], str(project)


def local_environment() -> dict[str, str]:
    # A conservative environment avoids forwarding app/provider token variables.
    # This is NOT a sandbox: local Rust projects and selected native tools execute
    # with the user's OS permissions and must therefore be trusted.
    permitted = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TEMP",
                 "TMP", "TMPDIR", "LOCALAPPDATA", "APPDATA", "CARGO_HOME", "RUSTUP_HOME",
                 "LD_LIBRARY_PATH", "LANG", "LC_ALL", "COMSPEC", "PATHEXT"}
    return {name: value for name, value in os.environ.items() if name.upper() in permitted}
