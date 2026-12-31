"""Exercise disconnect notifications from real Streamlit sessions without a network port."""
import asyncio
from unittest.mock import Mock, patch

from streamlit import config
from streamlit.runtime.runtime import Runtime, RuntimeConfig
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager

from ucryspy_web.cli import exit_after_last_tab
from ucryspy_web.quiet import capture_output


def test_last_tab_shutdown(tmp_path, monkeypatch):
    """Keep startup, other tabs and refreshes alive, then issue one final stop."""
    script = tmp_path / 'app.py'
    script.write_text('pass')
    monkeypatch.setattr(Runtime, '_instance', None)
    async def exercise():
        """Drive the same connect/disconnect methods as the browser WebSocket handler."""
        runtime = Runtime(RuntimeConfig(str(script), MemoryMediaFileStorage('/media'),
                                       MemoryUploadedFileManager('/upload')))
        await runtime.start()
        with patch('ucryspy_web.cli.signal.raise_signal', side_effect=lambda _:runtime.stop()) as stop:
            with exit_after_last_tab(.02):
                await asyncio.sleep(.04)
                stop.assert_not_called()
                first = runtime.connect_session(Mock(), {})
                second = runtime.connect_session(Mock(), {})
                runtime.disconnect_session(first)
                await asyncio.sleep(.04)
                stop.assert_not_called()
                runtime.disconnect_session(second)
                runtime.connect_session(Mock(), {}, existing_session_id=second)
                await asyncio.sleep(.04)
                stop.assert_not_called()
                runtime.disconnect_session(second)
                runtime.disconnect_session(second)
                await asyncio.wait_for(runtime.stopped, 2)
                stop.assert_called_once()
    # The production launcher explicitly disables file watching. Test the same
    # configuration; macOS FSEvents can crash while a temporary Runtime closes.
    previous = config.get_option("server.fileWatcherType")
    config.set_option("server.fileWatcherType", "none")
    try:
        asyncio.run(exercise())
    finally:
        config.set_option("server.fileWatcherType", previous)


def test_unwritable_log_does_not_block_launch(tmp_path):
    log_file = tmp_path / 'session.log'
    log_file.mkdir()
    with patch('ucryspy_web.quiet.log_path', return_value=log_file):
        capture_output()
