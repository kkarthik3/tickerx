"""Spike radar and screeners API (Phase 12)."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.security import CurrentUser, TraderUser
from app.scan import screens, spikes

router = APIRouter(tags=["scan"])


@router.get("/scan/spikes")
def spike_board(_: CurrentUser):
    return spikes.board()


@router.get("/scan/rsi")
def rsi_screen(_: CurrentUser):
    return screens.rsi_screen()


@router.get("/scan/basis")
def basis_screen(_: CurrentUser):
    return screens.basis_screen()


@router.get("/scan/iv")
def iv_screen(_: CurrentUser):
    return screens.iv_screen()


@router.post("/scan/iv", status_code=202)
def iv_scan(user: TraderUser):
    """Start the IV scan (about two NSE requests per F&O stock; at most once every 30 minutes)."""
    return screens.start_iv(user.id, user.role)
