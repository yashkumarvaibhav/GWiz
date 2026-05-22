"""/system/status — aggregate health + capability report.

Ported from partner's backend/main.py @app.get("/system/status") handler.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.config.system_status import system_status


router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status")
def get_system_status() -> dict[str, Any]:
    return system_status()
