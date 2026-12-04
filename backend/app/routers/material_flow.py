"""用料核准链路查询端点：场景总览、部位待判结论、核准单回查。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.services import material_flow as flow

router = APIRouter(prefix="/api/material-flow", tags=["用料核准链路"])


@router.get("/state")
def scenario_state() -> dict:
    """整个用料核准场景的可核对状态：部位结论、批次台账、申请、回执、流水。"""
    return flow.flow_state()


@router.get("/part-status")
def part_status(part: str = Query(..., description="文物部位，如 鼎腹 / 鼎足")) -> dict:
    """某部位的成分复核状态与证据（鼎腹应为可核对的「待判」）。"""
    return flow.part_status(part)


@router.get("/trace/{approval_no}")
def trace_approval(approval_no: str) -> dict:
    """按用料核准单号回查：核准依据、部位证据、核销流水与原开工实施记录。"""
    result = flow.trace_approval(approval_no)
    if result is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"用料核准单 {approval_no} 不存在")
    return result
