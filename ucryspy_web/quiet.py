"""Capture Python and native-library diagnostics for local desktop sessions."""
import os
from pathlib import Path
import sys


def log_path():
    """Return the per-user log location for the current platform."""
    if sys.platform == 'darwin':
        root = Path.home() / 'Library' / 'Logs'
    elif os.name == 'nt':
        root = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    else:
        root = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local' / 'state'))
    return root / 'UCrysPy' / 'session.log'


def capture_output():
    """Redirect process output, including shutdown-time writes, until process exit."""
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stream = path.open('a', encoding='utf-8', buffering=1)
    except OSError:
        # A restricted log directory must not prevent the GUI from starting.
        return
    for number, original in ((1,sys.stdout),(2,sys.stderr)):
        if original is not None:
            original.flush()
        try:
            os.dup2(stream.fileno(),number)
        except OSError:
            # A Windows GUI process may have no native console descriptors.
            pass
    sys.stdout = sys.stderr = stream
