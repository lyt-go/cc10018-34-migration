"""航次日期与报告周期的解析规则。

历史航次把起止日期写在一个文本框里，格式并不统一：
- 两端都是具体日期：``2026-08-01~2026-08-15``、``2026年8月1日至8月15日``；
- 只写到月或旬：``2026年6月上旬``、``2026-06``，无法确认具体哪一天；
- 完全无法识别的自由文本。

能确认到具体日期的记录拆成起始日/结束日；不能确认的保留原文并标为待核。
报告周期（如 ``2026-06~2026-08``）则按自然月展开成闭区间，边界日期必须包含在内。
"""
from __future__ import annotations

import calendar
import re
from datetime import date

CONFIRMED = "已确认"
PENDING = "待核"
UNFILLED = "未填写"

_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_CN_DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?")
_FUZZY_RE = re.compile(r"上旬|中旬|下旬|月初|月底|月末|前后|左右|暂定|待定")
_RANGE_SEP = r"(?:~|～|至|到|—|–)"

# 起止两端都是具体日期；第二端允许省略年份（如“2026年8月1日至8月15日”）。
_CN_RANGE_RE = re.compile(
    r"^\s*(?P<y1>\d{4})\s*年\s*(?P<m1>\d{1,2})\s*月\s*(?P<d1>\d{1,2})\s*日?\s*"
    + _RANGE_SEP
    + r"\s*(?:(?P<y2>\d{4})\s*年\s*)?(?:(?P<m2>\d{1,2})\s*月\s*)?"
    r"(?P<d2>\d{1,2})\s*日?\s*$"
)
_ISO_RANGE_RE = re.compile(
    r"^\s*(?P<y1>\d{4})[-/.](?P<m1>\d{1,2})[-/.](?P<d1>\d{1,2})\s*"
    + _RANGE_SEP
    + r"\s*(?:(?P<y2>\d{4})[-/.])?(?:(?P<m2>\d{1,2})[-/.])?(?P<d2>\d{1,2})\s*$"
)

_MONTH_RANGE_RE = re.compile(
    r"^\s*(?P<y1>\d{4})\s*[-/.年]\s*(?P<m1>\d{1,2})\s*月?"
    r"\s*(?:~|～|至|到|—|–|-)\s*"
    r"(?:(?P<y2>\d{4})\s*[-/.年]\s*)?(?P<m2>\d{1,2})\s*月?\s*$"
)
_MONTH_ONLY_RE = re.compile(r"^\s*(?P<y>\d{4})\s*[-/.年]\s*(?P<m>\d{1,2})\s*月?\s*$")
_QUARTER_RE = re.compile(r"^\s*(?P<y>\d{4})\s*年?\s*第?\s*(?P<q>[一二三四1-4])\s*季度\s*$")

_QUARTER_START_MONTH = {"一": 1, "二": 4, "三": 7, "四": 10,
                        "1": 1, "2": 4, "3": 7, "4": 10}


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_strict_date(value: str | None) -> date | None:
    """只接受新录入表单的 YYYY-MM-DD（允许不补零），供两个具体日期入口校验。"""
    if not value:
        return None
    match = re.fullmatch(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*", str(value))
    if not match:
        return None
    return _make_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def iso(value: date) -> str:
    return value.isoformat()


def _full_dates(raw: str) -> list[date]:
    found: list[tuple[int, date]] = []
    for pattern in (_ISO_DATE_RE, _CN_DATE_RE):
        for match in pattern.finditer(raw):
            parsed = _make_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if parsed is not None:
                found.append((match.start(), parsed))
    found.sort(key=lambda item: item[0])
    dates: list[date] = []
    seen: set[date] = set()
    for _, parsed in found:
        if parsed not in seen:
            seen.add(parsed)
            dates.append(parsed)
    return dates


def _range_match(raw: str) -> tuple[date, date] | None:
    for pattern in (_CN_RANGE_RE, _ISO_RANGE_RE):
        match = pattern.match(raw)
        if not match:
            continue
        year1 = int(match.group("y1"))
        month1 = int(match.group("m1"))
        day1 = int(match.group("d1"))
        year2 = int(match.group("y2") or year1)
        month2 = int(match.group("m2") or month1)
        day2 = int(match.group("d2"))
        start = _make_date(year1, month1, day1)
        end = _make_date(year2, month2, day2)
        if start is None or end is None or end < start:
            return None
        return start, end
    return None


def split_date_range(raw: str | None) -> tuple[str, str, str]:
    """把历史起止日期解析成 ``(起始日, 结束日, 日期状态)``。

    无法确认到具体日时返回 ``("", "", "待核")``；空文本返回未填写。
    任何自由文本都保留在调用方的 ``日期原文`` 字段里，这里不做丢弃。
    """
    text = str(raw or "").strip()
    if not text:
        return "", "", UNFILLED

    if _FUZZY_RE.search(text):
        return "", "", PENDING

    matched = _range_match(text)
    if matched is not None:
        return iso(matched[0]), iso(matched[1]), CONFIRMED

    dates = _full_dates(text)
    if len(dates) >= 2:
        start, end = dates[0], dates[1]
        if end < start:
            return "", "", PENDING
        return iso(start), iso(end), CONFIRMED
    if len(dates) == 1:
        # 文本里出现范围分隔符却只识别出一端，说明另一端没写成具体日期。
        if re.search(_RANGE_SEP, text):
            return "", "", PENDING
        return iso(dates[0]), iso(dates[0]), CONFIRMED
    return "", "", PENDING


def parse_period(raw: str | None) -> tuple[date, date] | None:
    """把报告监测周期解析成闭区间 ``(周期首日, 周期末日)``。

    ``2026-06~2026-08`` 会展开到 2026-06-01 至 2026-08-31；
    已经是具体日期的周期保持原样。边界日都算在周期内。
    """
    text = str(raw or "").strip()
    if not text:
        return None

    matched = _range_match(text)
    if matched is not None:
        return matched

    dates = _full_dates(text)
    if len(dates) >= 2:
        start, end = dates[0], dates[1]
        return (start, end) if end >= start else None
    if len(dates) == 1:
        return dates[0], dates[0]

    match = _MONTH_RANGE_RE.match(text)
    if match:
        year1 = int(match.group("y1"))
        month1 = int(match.group("m1"))
        year2 = int(match.group("y2") or year1)
        month2 = int(match.group("m2"))
        if not (1 <= month1 <= 12 and 1 <= month2 <= 12):
            return None
        start = _make_date(year1, month1, 1)
        end = _make_date(year2, month2, calendar.monthrange(year2, month2)[1])
        if start is None or end is None or end < start:
            return None
        return start, end

    match = _MONTH_ONLY_RE.match(text)
    if match:
        year = int(match.group("y"))
        month = int(match.group("m"))
        if not 1 <= month <= 12:
            return None
        start = _make_date(year, month, 1)
        end = _make_date(year, month, calendar.monthrange(year, month)[1])
        return (start, end) if start and end else None

    match = _QUARTER_RE.match(text)
    if match:
        year = int(match.group("y"))
        start_month = _QUARTER_START_MONTH[match.group("q")]
        end_month = start_month + 2
        start = _make_date(year, start_month, 1)
        end = _make_date(year, end_month, calendar.monthrange(year, end_month)[1])
        return (start, end) if start and end else None

    return None


def period_text(period: tuple[date, date] | None) -> str:
    if period is None:
        return ""
    return f"{iso(period[0])}~{iso(period[1])}"


def overlaps(
    start: str | date | None,
    end: str | date | None,
    period: tuple[date, date],
) -> bool:
    """判断航次起止日期是否与报告周期有交集，边界日期按闭区间处理。"""
    if not start or not end:
        return False
    try:
        start_date = date.fromisoformat(str(start))
        end_date = date.fromisoformat(str(end))
    except ValueError:
        return False
    if end_date < start_date:
        return False
    return start_date <= period[1] and end_date >= period[0]
