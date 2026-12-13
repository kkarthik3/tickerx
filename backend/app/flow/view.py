"""Serves tredye-noti's order-block view inside the platform (Phase 10), at ``/orderflow-view/``.

The files under ``ui/tredye/`` are byte-for-byte copies of tredye-noti's ``src/client/orderblock`` code and
``src/market/hours.js`` (a test compares them with the originals). They are assembled the way tredye-noti's
``src/client/orderblock/index.js`` does it: the theme module, then the data feed, then the six stage modules
inside one function scope. The platform swaps in its own data feed (``ui/platform-feed.js``, for tredye-noti's
``live-feed.js``) and adds ``ui/platform-overlay.js`` at the end of that scope (the market-lab block and the
agreement tag), and ``ui/platform.css`` after tredye-noti's styles.

These are static code and styles, no data: they are public like the rest of the built frontend. The view gets
its data from ``/api/v1/orderflow/funnel`` through the host page, with the signed-in user's token."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

UI = Path(__file__).parent / "ui"
TREDYE = UI / "tredye"
DARK_CSS = ["core-stage.css", "mobile-stack.css", "shell-ui.css"]         # tredye-noti DARK_CSS_FILES
LIGHT_CSS = "light-theme.css"
STAGE_JS = ["math-and-model.js", "stage-funnel.js", "tiles-tickets.js", "fx-inspector.js", "mobile-stack.js",
            "controls-boot.js"]                                           # tredye-noti STAGE_JS_MODULES
COPIED = [f"js/{n}" for n in ["theme-canvas.js", *STAGE_JS]] + [f"css/{n}" for n in [*DARK_CSS, LIGHT_CSS]] + ["hours.js"]

router = APIRouter(prefix="/orderflow-view", include_in_schema=False)
NO_CACHE = {"Cache-Control": "no-cache"}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def css_bundle() -> str:
    parts = [f"/* === {n} === */\n{_read(TREDYE / 'css' / n)}" for n in DARK_CSS]
    return "\n".join(parts + [f"/* === platform.css === */\n{_read(UI / 'platform.css')}"])


@lru_cache(maxsize=1)
def js_bundle() -> str:
    stage = "\n".join(f"/* === {n} === */\n{_read(TREDYE / 'js' / n)}" for n in STAGE_JS)
    overlay = _read(UI / "platform-overlay.js")
    return (f"/* === theme-canvas.js === */\n{_read(TREDYE / 'js' / 'theme-canvas.js')}\n"
            f"/* === platform-feed.js === */\n{_read(UI / 'platform-feed.js')}\n"
            f"/* === OrderBlock Stage Engine === */\n(function(){{\n\"use strict\";\n{stage}\n"
            f"/* === platform-overlay.js === */\n{overlay}\n}})();\n")


@router.get("/")
def page():
    return FileResponse(UI / "index.html", media_type="text/html", headers=NO_CACHE)


@router.get("/orderblock.css")
def css():
    return Response(css_bundle(), media_type="text/css; charset=utf-8", headers=NO_CACHE)


@router.get("/orderblock-light.css")
def light_css():
    return Response(f"/* === {LIGHT_CSS} === */\n{_read(TREDYE / 'css' / LIGHT_CSS)}",
                    media_type="text/css; charset=utf-8", headers=NO_CACHE)


@router.get("/orderblock.js")
def js():
    return Response(js_bundle(), media_type="application/javascript; charset=utf-8", headers=NO_CACHE)


@router.get("/market-hours.js")
def hours():
    return FileResponse(TREDYE / "hours.js", media_type="application/javascript; charset=utf-8", headers=NO_CACHE)
