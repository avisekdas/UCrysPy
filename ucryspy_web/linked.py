"""Show a pair of Plotly scenes with a shared browser-side orientation."""
from pathlib import Path
from uuid import uuid4

import streamlit as st
from streamlit.components.v1 import declare_component
from ucryspy_web.view import PALETTES

_plot = declare_component("linked_plot", path=str(Path(__file__).with_name("linked_plot")))


def linked_plot(figure, key, *, picker_key=None, frame_ref=None, trajectory=None,
                fit_viewport=False, theme="light"):
    """Render a rotatable scene, isolating camera updates to this app session."""
    if "camera_channel" not in st.session_state:
        st.session_state.camera_channel = uuid4().hex
    return _plot(picker_key=picker_key, frame_ref=frame_ref, trajectory=trajectory,
          figure=figure.to_json(), channel=st.session_state.camera_channel,
          fit_viewport=fit_viewport, theme=theme, palette=PALETTES[theme],
          key=key, default=None)
