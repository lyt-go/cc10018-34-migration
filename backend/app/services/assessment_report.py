"""评价报告领域服务：按监测周期选用结案材料，并保留原航次引用。

报告的交接口径是「监测周期」。选定材料时只读取结案交接记录里**已确认**的起止日期，
待核结案会单独列出但不能选；已经写进报告的航次快照不会被后续操作清掉，
因此已发布的旧报告回查时仍能看到它原来引用的航次（含日期原文）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.voyage_closure import closure_store
from app.services.voyage_dates import CONFIRMED, parse_period, period_text

MATERIAL_ACTION = "选用结案材料"
TITLE = "报告标题"
PERIOD = "监测周期"
AREA = "评价海域"
REFERENCES = "引用航次"
REFERENCE_IDS = "引用结案"
MATERIALS_AT = "材料选取时间"


def _match_period_filter(row: dict[str, Any], expected: str) -> bool:
    row_period = parse_period(str(row.get(PERIOD) or ""))
    wanted = parse_period(expected)
    if row_period is None or wanted is None:
        return expected.casefold() in str(row.get(PERIOD, "")).casefold()
    return row_period[0] <= wanted[1] and row_period[1] >= wanted[0]


class AssessmentReportService(BaseModuleService):
    MODULE = "assessment_report"
    ENTITY = "报告档案"
    OPERATION_TERM = "提交报告"
    LIST_FIELDS = [
        TITLE, PERIOD, AREA, "环境等级", "主要结论", "编制人", "报告状态",
        "备注说明", REFERENCES, REFERENCE_IDS,
    ]
    QUERY_FIELDS = LIST_FIELDS + [MATERIALS_AT]
    REQUIRED_FIELDS = [TITLE, PERIOD, AREA]
    STATUS_ORDER = ["编写中", "已提交", "已审定", "已发布"]
    ACTION_RULES = {
        "提交报告": "已提交", "审定通过": "已审定", "发布报告": "已发布",
        MATERIAL_ACTION: None,
    }
    NEGATIVE_ACTIONS = []

    # ---- 查询 ----
    def apply_filters(
        self,
        rows: list[dict[str, Any]],
        filters: dict[str, str],
    ) -> list[dict[str, Any]]:
        remaining = dict(filters)
        period_filter = remaining.pop(PERIOD, "").strip()
        if period_filter:
            rows = [row for row in rows if _match_period_filter(row, period_filter)]
        return super().apply_filters(rows, remaining)

    def material_candidates(
        self,
        entry_id: int,
        period_text_value: str | None = None,
    ) -> dict[str, Any] | None:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        raw_period = (period_text_value or str(entry.get(PERIOD) or "")).strip()
        period = parse_period(raw_period)
        if period is None:
            return {
                "period": raw_period,
                "period_range": "",
                "confirmed": [],
                "pending": [],
                "selected": list(entry.get(REFERENCE_IDS) or []),
                "message": "监测周期无法识别，请先补充为 2026-06~2026-08 这类格式",
            }
        selected_ids = {int(item) for item in (entry.get(REFERENCE_IDS) or [])
                        if str(item).lstrip("-").isdigit()}
        confirmed: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for closure in closure_store.candidates(period, include_pending=False)["confirmed"]:
            confirmed.append({**closure, "selected": int(closure["id"]) in selected_ids})
        for closure in closure_store.candidates(period, include_pending=True)["pending"]:
            pending.append({
                **closure,
                "selected": False,
                "selectable": False,
                "reason": "日期待核，需先在航次结案中补录起止日期",
            })
        return {
            "period": raw_period,
            "period_range": period_text(period),
            "confirmed": confirmed,
            "pending": pending,
            "selected": sorted(selected_ids),
            "message": "",
        }

    # ---- 动作 ----
    def execute_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        if action != MATERIAL_ACTION:
            entry, message = self.run_action(entry_id, action)
            return entry, message, {}
        return self._select_materials(entry_id, values or {})

    def _select_materials(
        self,
        entry_id: int,
        values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", {}

        raw_period = str(values.get(PERIOD) or entry.get(PERIOD) or "").strip()
        period = parse_period(raw_period)
        if period is None:
            return None, f"监测周期「{raw_period}」无法识别，无法按周期选用材料", {}

        refs = _collect_closure_refs(values)
        if not refs:
            return None, "请至少选择一份结案材料", {}

        chosen: list[dict[str, Any]] = []
        missing: list[str] = []
        unconfirmed: list[str] = []
        for ref in refs:
            closure = closure_store.active_for(str(ref)) if not str(ref).isdigit() else None
            if closure is None and str(ref).isdigit():
                candidate = closure_store.find(int(ref))
                if candidate is not None and candidate.get("结案状态") == "有效":
                    closure = candidate
            if closure is None:
                for row in closure_store.active_closures():
                    if str(row.get("结案编号")) == str(ref):
                        closure = row
                        break
            if closure is None:
                missing.append(str(ref))
                continue
            if closure.get("日期状态") != CONFIRMED:
                unconfirmed.append(str(closure.get("结案编号") or closure.get("id")))
                continue
            from app.services.voyage_dates import overlaps
            if not overlaps(closure.get("起始日期"), closure.get("结束日期"), period):
                return None, (
                    f"结案 {closure.get('结案编号')} 的起止日期不在监测周期 {raw_period} 内"
                ), {}
            chosen.append(closure)

        if missing:
            return None, f"找不到有效结案：{'、'.join(missing)}", {}
        if unconfirmed:
            return None, (
                f"结案 {'、'.join(unconfirmed)} 日期待核，需先补录起止日期再编报"
            ), {}

        snapshots: list[dict[str, Any]] = []
        existing = [item for item in (entry.get(REFERENCES) or []) if isinstance(item, dict)]
        by_identity = {str(item.get("航次身份")): item for item in existing}
        ids: list[int] = [int(item) for item in (entry.get(REFERENCE_IDS) or [])
                          if str(item).lstrip("-").isdigit()]
        for closure in chosen:
            identity = str(closure.get("航次身份"))
            snapshot = closure_store.snapshot(closure, period)
            by_identity[identity] = snapshot
            if int(closure["id"]) not in ids:
                ids.append(int(closure["id"]))
        snapshots = list(by_identity.values())

        from datetime import datetime
        entry[REFERENCES] = snapshots
        entry[REFERENCE_IDS] = sorted(ids)
        entry[MATERIALS_AT] = datetime.now().replace(microsecond=0).isoformat()
        entry["pending"] = entry.get("status") != self.STATUS_ORDER[-1]
        message = (
            f"已按监测周期 {raw_period} 选用 {len(chosen)} 份结案材料，"
            f"报告当前引用 {len(snapshots)} 个航次"
        )
        return entry, message, {
            "period": raw_period,
            "period_range": period_text(period),
            "selected": [closure_store.snapshot(c, period) for c in chosen],
            "references": snapshots,
        }


def _collect_closure_refs(values: dict[str, Any]) -> list[Any]:
    for key in ("closure_ids", "结案id", "结案ids", "引用结案"):
        if key in values and values[key]:
            raw = values[key]
            return list(raw) if isinstance(raw, (list, tuple)) else [raw]
    for key in ("结案编号", "closure_nos", "结案编号s"):
        if key in values and values[key]:
            raw = values[key]
            return list(raw) if isinstance(raw, (list, tuple)) else [raw]
    if values.get("closure_id"):
        return [values["closure_id"]]
    return []


def backfill_published_references() -> int:
    """为没有引用航次的历史报告补一份原航次快照，保证旧报告回查仍能看到引用。

    只回填日期已确认的结案；待核结案从未被正式选用，不自动挂到报告上。
    已经有 ``引用航次`` 的报告（包括种子里的旧报告）保持原样。
    """
    service = AssessmentReportService()
    touched = 0
    for row in service._rows():
        if row.get(REFERENCES):
            continue
        period = parse_period(str(row.get(PERIOD) or ""))
        area = str(row.get(AREA) or "")
        if period is None or not area:
            continue
        snapshots: list[dict[str, Any]] = []
        ids: list[int] = []
        for closure in closure_store.candidates(period)["confirmed"]:
            if area and area not in str(closure.get("调查海域") or ""):
                continue
            snapshots.append(closure_store.snapshot(closure, period))
            ids.append(int(closure["id"]))
        if snapshots:
            row[REFERENCES] = snapshots
            row[REFERENCE_IDS] = sorted(set(ids))
            touched += 1
    return touched
