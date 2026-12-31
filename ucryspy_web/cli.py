"""Command-line entry point for the local browser application."""
from pathlib import Path
import asyncio
from contextlib import contextmanager
from functools import wraps
import signal
import sys
from streamlit.runtime.runtime import Runtime, RuntimeState
from streamlit.web import cli


@contextmanager
def exit_after_last_tab(grace_seconds=5.0):
    """Request graceful server shutdown after the final WebSocket stays disconnected."""
    disconnect = Runtime.disconnect_session
    timer = None

    def stop_if_empty(runtime):
        """Use Streamlit's normal termination handler if no browser has reconnected."""
        if runtime.state == RuntimeState.NO_SESSIONS_CONNECTED:
            signal.raise_signal(signal.SIGTERM)

    @wraps(disconnect)
    def on_disconnect(runtime, session_id, *args, **kwargs):
        """Schedule a fresh reconnection window when the final active session leaves."""
        nonlocal timer
        was_active = runtime.is_active_session(session_id)
        disconnect(runtime, session_id, *args, **kwargs)
        if was_active and runtime.state == RuntimeState.NO_SESSIONS_CONNECTED:
            if timer is not None:
                timer.cancel()
            timer = asyncio.get_running_loop().call_later(grace_seconds, stop_if_empty, runtime)

    Runtime.disconnect_session = on_disconnect
    try:
        yield
    finally:
        Runtime.disconnect_session = disconnect
        if timer is not None:
            timer.cancel()


def main():
    """Launch Streamlit on loopback with the installed UCrysPy application."""
    if not any(arg in ('--help','-h','--version') for arg in sys.argv[1:]):
        from ucryspy_web.quiet import capture_output
        capture_output()
    app = Path(__file__).with_name('app.py')
    sys.argv = ['streamlit','run',str(app),'--server.address=127.0.0.1',
                '--global.developmentMode=false','--browser.gatherUsageStats=false','--server.headless=false','--server.showEmailPrompt=false','--server.fileWatcherType=none',*sys.argv[1:]]
    with exit_after_last_tab():
        return cli.main()
