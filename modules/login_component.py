"""Mount the bundled React login on EchoMind's unauthenticated route."""

from functools import lru_cache
from pathlib import Path

import streamlit as st

from modules.visuals import voice_visual

DIST = Path(__file__).resolve().parents[1] / "frontend" / "auth" / "dist"


@lru_cache(maxsize=1)
def _component():
    # An internal newline distinguishes minified inline content from asset paths.
    prefix = "/* EchoMind login bundle */\n"
    return st.components.v2.component(
        "echomind_auth",
        html='<div class="auth-mount"></div>',
        css=prefix + (DIST / "auth.css").read_text(encoding="utf-8"),
        js=prefix + (DIST / "auth.js").read_text(encoding="utf-8"),
    )


def render_auth(config: dict, response: dict) -> dict | None:
    result = _component()(
        key="react_auth",
        data={"config": config, "response": response, "voice": voice_visual()},
        on_submit_change=lambda: None,
    )
    return result.get("submit")
