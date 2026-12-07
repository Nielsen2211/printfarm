"""The command the owner runs once to add Spoolmill's root helpers (printer network, system updates)
to an install made before those features. Packages and the Pi image bring them along."""
import os
from pathlib import Path


def install_command() -> str:
    root = Path(__file__).resolve().parents[1]
    try:
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        user = ""
    # a root install ('spoolmill' system user, e.g. /opt/spoolmill and the Pi image) or one in the owner's own folder
    root_users = ("spoolmill", "printfarm", "root")  # legacy-name: the service user from before the rename
    return f"sudo {root}/install.sh" if user in root_users else f"cd {root} && ./install.sh"
