"""航次日期迁移、结案交接与报告选材的专用接口。

这些接口承载跨模块语义，不放进通用资源路由：
- 存量航次日期迁移（幂等）；
- 航次结案与受理回执（重复完成不产生第二份有效结案）；
- 评价报告按监测周期读取可用结案材料。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult
from app.services import service_for
from app.services.voyage_closure import closure_store

router = APIRouter(prefix="/api", tags=["航次日期与结案"])


def _voyage_service():
    service = service_for("research_voyage")
    if service is None:
        raise HTTPException(status_code=500, detail="调查航次服务未注册")
    return service


def _report_service():
    service = service_for("assessment_report")
    if service is None:
        raise HTTPException(status_code=500, detail="评价报告服务未注册")
    return service


@router.post("/research_voyage/migrate-dates", response_model=ActionResult)
def migrate_dates() -> ActionResult:
    """把存量航次的单文本框日期迁移成起止日；重复调用只补缺不重复改写。"""
    changed = _voyage_service().migrate_legacy_dates()
    return ActionResult(ok=True, message=f"已迁移 {changed} 条航次日期")


@router.get("/research_voyage/{entry_id}/closures", response_model=dict)
def voyage_closures(entry_id: int) -> dict[str, Any]:
    payload = _voyage_service().closures_for(entry_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"航次档案 {entry_id} 不存在或已归档")
    return payload


@router.get("/closures", response_model=dict)
def list_closures(
    period: str | None = Query(default=None, description="报告监测周期，如 2026-06~2026-08"),
    date_status: str | None = Query(default=None, description="已确认/待核/未填写"),
) -> dict[str, Any]:
    if period:
        from app.services.voyage_dates import parse_period, period_text

        parsed = parse_period(period)
        if parsed is None:
            raise HTTPException(status_code=422, detail=f"监测周期「{period}」无法识别")
        groups = closure_store.candidates(parsed)
        items = [
            *({"group": "confirmed", **row} for row in groups["confirmed"]),
            *({"group": "pending", **row} for row in groups["pending"]),
        ]
        return {
            "period": period,
            "period_range": period_text(parsed),
            "items": items,
            "total": len(items),
        }
    rows = closure_store.active_closures()
    if date_status:
        rows = [row for row in rows if row.get("日期状态") == date_status]
    return {"period": "", "items": rows, "total": len(rows)}


@router.get("/closures/receipts", response_model=dict)
def list_receipts(
    closure_id: int | None = Query(default=None),
    voyage_no: str | None = Query(default=None),
) -> dict[str, Any]:
    """受理回执永远可查，包括被归并的历史结案。"""
    from app.services.voyage_closure import voyage_identity

    rows = closure_store.receipts()
    if closure_id is not None:
        rows = [row for row in rows if int(row.get("结案id") or 0) == closure_id]
    if voyage_no:
        identity = voyage_identity(voyage_no)
        rows = [row for row in rows if row.get("航次身份") == identity]
    return {"items": rows, "total": len(rows)}


@router.get("/assessment_report/{entry_id}/materials", response_model=dict)
def report_materials(
    entry_id: int,
    period: str | None = Query(default=None, description="覆盖报告当前的监测周期"),
) -> dict[str, Any]:
    """报告工作台按监测周期读取已确认的结案材料，待核结案单列且不可选。"""
    payload = _report_service().material_candidates(entry_id, period)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"报告档案 {entry_id} 不存在或已归档")
    return payload
