"""调查航次领域服务。

日期从单一「起止日期」文本迁移为明确的起始日/结束日：
- 存量记录由 ``migrate_legacy_dates`` 幂等迁移，无法确认到具体日的保留原文并标待核；
- 新录入只接受两个具体日期，结束日不得早于起始日；
- 同一航次重复完成只保留一份有效结案，旧受理回执继续可查。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.voyage_closure import closure_store, voyage_identity
from app.services.voyage_dates import (
    CONFIRMED,
    iso,
    parse_period,
    parse_strict_date,
    split_date_range,
)

VOYAGE_NO = "航次编号"
AREA = "调查海域"
LEGACY_RANGE = "起止日期"
START = "起始日期"
END = "结束日期"
DATE_STATUS = "日期状态"
DATE_SOURCE = "日期原文"
TARGET = "调查目标"
PEOPLE = "参与人员"
SHIP = "船舶名称"
STATE = "航次状态"
NOTE = "备注说明"


def _row_identity(row: dict[str, Any]) -> str:
    return voyage_identity(row.get(VOYAGE_NO), row.get("id"))


def migrate_legacy_row(row: dict[str, Any]) -> bool:
    """就地把一条航次的历史日期迁移为起止日期，返回是否有改动。

    幂等：已迁移过的记录只补缺失字段，不覆盖已确认的起止日。
    """
    changed = False
    legacy = str(row.get(LEGACY_RANGE) or row.get(DATE_SOURCE) or "")

    if not str(row.get(DATE_SOURCE) or "") and legacy:
        row[DATE_SOURCE] = legacy
        changed = True

    current_status = str(row.get(DATE_STATUS) or "")
    has_dates = bool(row.get(START) or row.get(END))

    if current_status == CONFIRMED and has_dates:
        if not str(row.get(LEGACY_RANGE) or ""):
            row[LEGACY_RANGE] = f"{row[START]}~{row[END]}"
            changed = True
        return changed

    parsed_start, parsed_end, parsed_status = split_date_range(legacy)
    if current_status == CONFIRMED and has_dates:
        # 已经是确认过的具体日期，保留它们，只保证原文字段完整。
        if not str(row.get(LEGACY_RANGE) or ""):
            row[LEGACY_RANGE] = f"{row[START]}~{row[END]}"
            changed = True
        return changed

    if parsed_status == CONFIRMED:
        if row.get(START) != parsed_start or row.get(END) != parsed_end:
            row[START] = parsed_start
            row[END] = parsed_end
            changed = True
        if row.get(DATE_STATUS) != CONFIRMED:
            row[DATE_STATUS] = CONFIRMED
            changed = True
        canonical = f"{parsed_start}~{parsed_end}"
        if row.get(LEGACY_RANGE) != canonical:
            row[LEGACY_RANGE] = canonical
            changed = True
    else:
        # 待核/未填写时起止日期保持空白（字段必须存在），原文必须原样保留。
        if row.get(START) != "":
            row[START] = ""
            changed = True
        if row.get(END) != "":
            row[END] = ""
            changed = True
        if row.get(DATE_STATUS) != parsed_status:
            row[DATE_STATUS] = parsed_status
            changed = True
        if legacy and row.get(LEGACY_RANGE) != legacy:
            row[LEGACY_RANGE] = legacy
            changed = True
    return changed


class ResearchVoyageService(BaseModuleService):
    MODULE = "research_voyage"
    ENTITY = "航次档案"
    OPERATION_TERM = "确认出航"
    LIST_FIELDS = [
        VOYAGE_NO, AREA, LEGACY_RANGE, START, END, DATE_STATUS, DATE_SOURCE,
        TARGET, PEOPLE, SHIP, STATE, NOTE,
    ]
    QUERY_FIELDS = LIST_FIELDS + ["报告周期"]
    REQUIRED_FIELDS = [VOYAGE_NO, AREA]
    STATUS_ORDER = ["策划中", "已确认", "执行中", "已完成"]
    ACTION_RULES = {"确认出航": "已确认", "开始执行": "执行中", "完成航次": "已完成"}
    NEGATIVE_ACTIONS = []

    # ---- 日期 ----
    def migrate_legacy_dates(self) -> int:
        changed = 0
        for row in self._rows():
            if migrate_legacy_row(row):
                changed += 1
        return changed

    def apply_filters(
        self,
        rows: list[dict[str, Any]],
        filters: dict[str, str],
    ) -> list[dict[str, Any]]:
        remaining = dict(filters)

        date_status = remaining.pop(DATE_STATUS, "").strip()
        if date_status:
            rows = [row for row in rows if str(row.get(DATE_STATUS) or "") == date_status]

        period_filter = remaining.pop("报告周期", "").strip()
        legacy = remaining.pop(LEGACY_RANGE, "").strip()
        start_filter = remaining.pop(START, "").strip()
        end_filter = remaining.pop(END, "").strip()

        # 报告侧按监测周期筛选：起始日/结束日都算闭区间，边界日期不会掉出。
        period = parse_period(period_filter) if period_filter else None
        if period is not None:
            rows = [
                row for row in rows
                if row.get(DATE_STATUS) == CONFIRMED
                and _within(row.get(START), row.get(END), period)
            ]
        elif start_filter or end_filter:
            if start_filter:
                rows = [row for row in rows if str(row.get(START) or "") >= start_filter]
            if end_filter:
                rows = [row for row in rows if str(row.get(END) or "") <= end_filter]

        if legacy:
            rows = [
                row for row in rows
                if legacy.casefold() in str(row.get(LEGACY_RANGE, "")).casefold()
                or legacy.casefold() in str(row.get(DATE_SOURCE, "")).casefold()
            ]

        return super().apply_filters(rows, remaining)

    # ---- 登记 ----
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return self.create_voyage(values)

    def create_voyage(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        payload = dict(values)
        legacy = str(payload.get(LEGACY_RANGE) or "").strip()
        raw_start = str(payload.get(START) or "").strip()
        raw_end = str(payload.get(END) or "").strip()

        # 旧格式（单文本框）继续可用，但会被规范化成两个日期；无法确认的标待核。
        if legacy and not (raw_start or raw_end):
            start, end, status = split_date_range(legacy)
            payload[DATE_SOURCE] = legacy
            payload[START], payload[END] = start, end
            payload[DATE_STATUS] = status
        else:
            start_date = parse_strict_date(raw_start)
            end_date = parse_strict_date(raw_end)
            if raw_start and start_date is None:
                return None, [f"{START}（须为 YYYY-MM-DD）"]
            if raw_end and end_date is None:
                return None, [f"{END}（须为 YYYY-MM-DD）"]
            if start_date is None or end_date is None:
                missing_dates = [
                    name for name, value, parsed in (
                        (START, raw_start, start_date), (END, raw_end, end_date))
                    if not value or parsed is None
                ]
                return None, missing_dates
            if end_date < start_date:
                return None, [f"{END}不得早于{START}"]
            payload[START] = iso(start_date)
            payload[END] = iso(end_date)
            payload[DATE_STATUS] = CONFIRMED
            payload[DATE_SOURCE] = f"{iso(start_date)}~{iso(end_date)}"
            payload[LEGACY_RANGE] = payload[DATE_SOURCE]

        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(payload.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        entry, errors = super().create_entry(payload)
        if entry is None:
            return None, errors
        # 登记即完成资料迁移，保证列表里能直接看到起止日与日期状态。
        migrate_legacy_row(entry)
        entry[STATE] = entry["status"]
        return entry, []

    # ---- 动作 ----
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message, _ = self.execute_action(entry_id, action)
        return entry, message

    def execute_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", {}
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", {}

        migrate_legacy_row(entry)

        if action == "完成航次":
            return self._complete(entry, values or {})

        entry, message = super().run_action(entry_id, action)
        entry["航次状态"] = entry["status"]
        # 结案只在完成航次时产生；出航/执行阶段还没有可交给报告的结案材料。
        extra: dict[str, Any] = {"receipt": None, "closure": None, "needs_dates": False}
        if action == "确认出航" and entry.get(DATE_STATUS) != CONFIRMED:
            message = f"{message}；日期待核，完成后需补录起止日期才能编报"
        return entry, message, extra

    def _complete(
        self,
        entry: dict[str, Any],
        values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        identity = _row_identity(entry)
        raw_start = str(values.get(START) or "").strip()
        raw_end = str(values.get(END) or "").strip()
        legacy = str(values.get(LEGACY_RANGE) or values.get(DATE_SOURCE) or "").strip()

        # 重发时补齐日期：两个具体日期优先，其次旧格式文本。
        if raw_start or raw_end:
            start_date = parse_strict_date(raw_start)
            end_date = parse_strict_date(raw_end)
            if start_date is None or end_date is None:
                return None, f"完成航次需同时提供{START}和{END}（YYYY-MM-DD）", {
                    "receipt": None, "closure": closure_store.active_for(identity),
                    "needs_dates": True,
                }
            if end_date < start_date:
                return None, f"{END}不得早于{START}", {
                    "receipt": None, "closure": closure_store.active_for(identity),
                    "needs_dates": True,
                }
            entry[START] = iso(start_date)
            entry[END] = iso(end_date)
            entry[DATE_STATUS] = CONFIRMED
            entry[DATE_SOURCE] = f"{iso(start_date)}~{iso(end_date)}"
            entry[LEGACY_RANGE] = entry[DATE_SOURCE]
        elif legacy:
            entry[DATE_SOURCE] = entry.get(DATE_SOURCE) or legacy
            entry[LEGACY_RANGE] = legacy
            migrate_legacy_row(entry)

        entry, message = super().run_action(entry["id"], "完成航次")
        if entry is None:
            return None, message, {}
        entry["航次状态"] = entry["status"]

        closure, created, receipt = closure_store.ensure_closure(
            entry, source="完成航次受理（新版日期）" if values else "完成航次受理",
        )

        if closure.get(DATE_STATUS) != CONFIRMED:
            message = "航次已受理完成，但日期无法确认，需补录起止日期后才能编报"
        else:
            message = "航次已完成，结案已登记，可在报告中选用"
        return entry, message, {
            "closure": closure,
            "receipt": receipt,
            "needs_dates": closure.get(DATE_STATUS) != CONFIRMED,
            "created": created,
        }

    # ---- 结案 ----
    def closures_for(self, entry_id: int) -> dict[str, Any] | None:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        identity = _row_identity(entry)
        return {
            "active": closure_store.active_for(identity),
            "history": closure_store.history_for(identity),
            "receipts": [
                item for item in closure_store.receipts()
                if item.get("航次身份") == identity
            ],
        }

    def _rows(self) -> list[dict[str, Any]]:
        from app.store import store
        return store.rows(self.MODULE)


def _within(start: Any, end: Any, period: tuple) -> bool:
    from app.services.voyage_dates import overlaps
    return overlaps(start, end, period)


def migrate_all() -> int:
    """启动时迁移存量航次，并为已完成航次补建结案；重复执行不会重复改动。"""
    service = ResearchVoyageService()
    changed = service.migrate_legacy_dates()
    for row in service._rows():
        if row.get("status") != "已完成":
            continue
        identity = _row_identity(row)
        if closure_store.active_for(identity) is None:
            closure_store.ensure_closure(row, source="存量结案迁移")
    return changed
