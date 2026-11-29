"""结案交接记录：航次完成时留一份不可随意改写的结案快照，供评价报告按周期选用。

约束：
- 每个航次身份（按航次编号归一）最多一份「有效」结案；重复受理只返回原结案与回执。
- 被归并的历史结案不删除，原受理回执继续可查。
- 待核日期与已确认日期分开登记，报告选用时只读已确认的起止日期。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.voyage_dates import (
    CONFIRMED,
    UNFILLED,
    overlaps,
    parse_period,
    period_text,
    split_date_range,
)

ACTIVE = "有效"
MERGED = "已归并"


def voyage_identity(voyage_no: str | None, fallback: object = "") -> str:
    """把同一航次的不同写法归一成一个稳定身份。"""
    text = str(voyage_no or "").strip()
    if not text:
        return f"VOYAGE-{fallback}"
    return "".join(text.split()).casefold()


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _year_of(raw: str) -> int | None:
    digits = "".join(ch if ch.isdigit() else " " for ch in raw).split()
    for part in digits:
        if len(part) == 4:
            return int(part)
    return None


class ClosureStore:
    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []
        self._receipts: list[dict[str, Any]] = []
        self._seq = 0
        self._receipt_seq = 0

    # ---- 基础访问 ----
    def rows(self) -> list[dict[str, Any]]:
        return self._rows

    def receipts(self) -> list[dict[str, Any]]:
        return self._receipts

    def find(self, closure_id: int) -> dict[str, Any] | None:
        for row in self._rows:
            if int(row.get("id", 0)) == int(closure_id):
                return row
        return None

    def active_for(self, identity: str) -> dict[str, Any] | None:
        for row in self._rows:
            if row.get("航次身份") == identity and row.get("结案状态") == ACTIVE:
                return row
        return None

    def history_for(self, identity: str) -> list[dict[str, Any]]:
        return [row for row in self._rows if row.get("航次身份") == identity]

    def _next_id(self, year: int | None) -> tuple[int, str]:
        self._seq += 1
        prefix_year = year or datetime.now().year
        return self._seq, f"CLS-{prefix_year}{self._seq:04d}"

    # ---- 受理 ----
    def ensure_closure(
        self,
        voyage: dict[str, Any],
        *,
        source: str,
        accepted_at: str | None = None,
    ) -> tuple[dict[str, Any], bool, dict[str, Any]]:
        """为航次登记/复用一份有效结案。

        返回 ``(有效结案, 是否新建, 本次受理回执)``。重复调用不会产生第二份有效结案。
        """
        identity = voyage_identity(voyage.get("航次编号"), voyage.get("id"))
        raw = str(voyage.get("日期原文") or voyage.get("起止日期") or "")
        start = str(voyage.get("起始日期") or "")
        end = str(voyage.get("结束日期") or "")
        date_status = str(voyage.get("日期状态") or "")
        if not date_status:
            parsed_start, parsed_end, date_status = split_date_range(raw)
            start = start or parsed_start
            end = end or parsed_end

        timestamp = accepted_at or _now()
        active = self.active_for(identity)

        if active is not None:
            result = "重复提交，沿用原结案"
            if date_status == CONFIRMED and active.get("日期状态") != CONFIRMED:
                active.update({
                    "起始日期": start,
                    "结束日期": end,
                    "日期状态": CONFIRMED,
                    "补录时间": timestamp,
                })
                result = "补录日期后继续受理"
            elif date_status == CONFIRMED and (
                str(active.get("起始日期") or "") != start
                or str(active.get("结束日期") or "") != end
            ):
                # 同一航次只保留一个当前身份；已发布报告引用的是快照，不受影响。
                active.update({
                    "起始日期": start,
                    "结束日期": end,
                    "日期原文": raw or active.get("日期原文"),
                    "更新时间": timestamp,
                })
                result = "更新日期后继续受理"
            receipt = self._append_receipt(
                active,
                identity=identity,
                result=result,
                source=source,
                timestamp=timestamp,
                accepted=True,
                needs_dates=active.get("日期状态") != CONFIRMED,
                raw=raw,
            )
            return active, False, receipt

        year = _year_of(raw) or _year_of(start)
        closure_id, closure_no = self._next_id(year)
        closure = {
            "id": closure_id,
            "结案编号": closure_no,
            "航次身份": identity,
            "航次编号": str(voyage.get("航次编号") or ""),
            "航次记录id": voyage.get("id"),
            "调查海域": str(voyage.get("调查海域") or ""),
            "调查目标": str(voyage.get("调查目标") or ""),
            "起始日期": start,
            "结束日期": end,
            "日期状态": date_status or UNFILLED,
            "日期原文": raw,
            "结案状态": ACTIVE,
            "受理回执": "",
            "受理时间": timestamp,
            "来源": source,
            "归并至": None,
        }
        # 同一身份此前被归并的历史结案保留下来，只更新归并指向。
        for row in self.history_for(identity):
            if row.get("结案状态") != ACTIVE:
                row["归并至"] = closure_id
        self._rows.append(closure)
        receipt = self._append_receipt(
            closure,
            identity=identity,
            result="首次受理",
            source=source,
            timestamp=timestamp,
            accepted=True,
            needs_dates=closure["日期状态"] != CONFIRMED,
            raw=raw,
        )
        closure["受理回执"] = receipt["受理回执"]
        return closure, True, receipt

    def merge_duplicates(self) -> int:
        """把同一身份的重复有效结案归并到最早一份，保留全部历史与回执。"""
        seen: dict[str, dict[str, Any]] = {}
        merged = 0
        for row in self._rows:
            if row.get("结案状态") != ACTIVE:
                continue
            identity = str(row.get("航次身份") or "")
            keeper = seen.get(identity)
            if keeper is None:
                seen[identity] = row
                continue
            row["结案状态"] = MERGED
            row["归并至"] = keeper.get("id")
            merged += 1
        return merged

    def _append_receipt(
        self,
        closure: dict[str, Any],
        *,
        identity: str,
        result: str,
        source: str,
        timestamp: str,
        accepted: bool,
        needs_dates: bool,
        raw: str,
    ) -> dict[str, Any]:
        self._receipt_seq += 1
        year = _year_of(raw) or datetime.now().year
        receipt = {
            "id": self._receipt_seq,
            "受理回执": f"RCPT-{year}{self._receipt_seq:04d}",
            "结案编号": closure.get("结案编号"),
            "结案id": closure.get("id"),
            "航次身份": identity,
            "航次编号": closure.get("航次编号"),
            "结果": result,
            "来源": source,
            "受理时间": timestamp,
            "已受理": accepted,
            "需补日期": needs_dates,
            "日期原文": raw,
            "起始日期": closure.get("起始日期"),
            "结束日期": closure.get("结束日期"),
            "日期状态": closure.get("日期状态"),
        }
        self._receipts.append(receipt)
        return receipt

    # ---- 查询 ----
    def active_closures(self) -> list[dict[str, Any]]:
        return [row for row in self._rows if row.get("结案状态") == ACTIVE]

    def candidates(
        self,
        period: tuple,
        *,
        include_pending: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        confirmed: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in self.active_closures():
            identity = str(row.get("航次身份") or "")
            if identity in seen:
                continue
            if row.get("日期状态") == CONFIRMED and overlaps(
                row.get("起始日期"), row.get("结束日期"), period
            ):
                confirmed.append(row)
                seen.add(identity)
            elif include_pending and row.get("日期状态") != CONFIRMED and _pending_hits_period(row, period):
                pending.append(row)
                seen.add(identity)
        confirmed.sort(key=lambda row: (str(row.get("起始日期")), str(row.get("结案编号"))))
        pending.sort(key=lambda row: str(row.get("结案编号")))
        return {"confirmed": confirmed, "pending": pending}

    def snapshot(self, closure: dict[str, Any], period: tuple | None = None) -> dict[str, Any]:
        """写进报告里的结案材料快照：保留原航次引用与日期原文。"""
        return {
            "closure_id": closure.get("id"),
            "结案编号": closure.get("结案编号"),
            "航次身份": closure.get("航次身份"),
            "航次编号": closure.get("航次编号"),
            "航次记录id": closure.get("航次记录id"),
            "调查海域": closure.get("调查海域"),
            "起始日期": closure.get("起始日期"),
            "结束日期": closure.get("结束日期"),
            "日期状态": closure.get("日期状态"),
            "日期原文": closure.get("日期原文"),
            "受理回执": closure.get("受理回执"),
            "报告周期": period_text(period),
        }

    @staticmethod
    def describe_snapshot(snapshot: dict[str, Any]) -> str:
        dates = (
            f"{snapshot['起始日期']}~{snapshot['结束日期']}"
            if snapshot.get("起始日期") and snapshot.get("结束日期")
            else str(snapshot.get("日期原文") or "日期待核")
        )
        return f"{snapshot.get('航次编号') or '航次'}（{dates}，{snapshot.get('日期状态') or '待核'}）"

    def reset(self) -> None:
        self._rows.clear()
        self._receipts.clear()
        self._seq = 0
        self._receipt_seq = 0


def _pending_hits_period(row: dict[str, Any], period: tuple) -> bool:
    """待核日期没有具体起止日，只能从原文里找年月判断是否落在报告周期内。"""
    raw = str(row.get("日期原文") or "")
    if not raw:
        return False
    import re

    match = re.search(r"(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})", raw)
    if not match:
        # 原文完全无法定位年月时仍列出，让报告员自己判断，但不计入已确认。
        return True
    guessed = parse_period(f"{match.group(1)}-{int(match.group(2)):02d}")
    if guessed is None:
        return True
    return overlaps(guessed[0].isoformat(), guessed[1].isoformat(), period)


closure_store = ClosureStore()
