"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。"""
from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


def _export_value(value: Any) -> Any:
    """把结构化字段（如报告的引用航次）导出成可读文本，而不是 Python 字典字面量。"""
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                dates = (
                    f"{item.get('起始日期')}~{item.get('结束日期')}"
                    if item.get("起始日期") and item.get("结束日期")
                    else str(item.get("日期原文") or "日期待核")
                )
                parts.append(
                    f"{item.get('航次编号') or '航次'}（{dates}，"
                    f"{item.get('日期状态') or '待核'}）"
                )
            else:
                parts.append(str(item))
        return "；".join(parts)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


def _filters(service, request: Request) -> dict[str, str]:
    allowed = set(service.LIST_FIELDS) | set(getattr(service, "QUERY_FIELDS", []))
    return {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in allowed and value.strip()
    }


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    items, total = service.list_entries(
        filters=_filters(service, request), keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    items, _ = service.list_entries(
        filters=_filters(service, request), keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [
            item.get("id"),
            *(_export_value(item.get(field)) for field in service.LIST_FIELDS),
            item.get("status", ""),
        ]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少或无效字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message, extra = service.execute_action(
        entry_id, payload.action.strip(), payload.values)
    return ActionResult(
        ok=entry is not None, message=message, entry=entry, data=extra or None)
