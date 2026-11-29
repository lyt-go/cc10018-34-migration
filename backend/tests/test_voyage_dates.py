"""航次日期迁移、结案受理与报告选材的回归测试。

覆盖需求：
- 存量/新录入日期迁移成明确的起始日、结束日，无法确认的保留原文并标待核；
- 新录入两个具体日期，结束日不得早于起始日；
- 报告按监测周期选材，边界日期不掉出筛选；
- 重复完成同一航次只产生一份有效结案，原回执继续可查；
- 旧格式提交后切到新版两个日期，重发时能确认上一笔状态并继续编报；
- 已发布旧报告回查仍能看到原航次引用（含日期原文）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.voyage_dates import parse_period, split_date_range

client = TestClient(app)


def _voyage(entry_id: int) -> dict:
    resp = client.get(f"/api/research_voyage/{entry_id}")
    assert resp.status_code == 200
    return resp.json()


def _active_closure(entry_id: int) -> dict | None:
    resp = client.get(f"/api/research_voyage/{entry_id}/closures")
    assert resp.status_code == 200
    return resp.json()["active"]


class TestDateParsing:
    @pytest.mark.parametrize(
        "raw,start,end",
        [
            ("2026-08-01~2026-08-15", "2026-08-01", "2026-08-15"),
            ("2026年8月1日至8月15日", "2026-08-01", "2026-08-15"),
            ("2026/8/1-2026/8/15", "2026-08-01", "2026-08-15"),
            ("2026-08-01 至 2026-08-15 遇台风顺延", "2026-08-01", "2026-08-15"),
        ],
    )
    def test_confirmed_ranges(self, raw, start, end):
        assert split_date_range(raw)[:2] == (start, end)

    @pytest.mark.parametrize(
        "raw",
        ["2026年6月上旬", "2026-06", "2026-06~2026-08", "见航前会议纪要", "2026年6月"],
    )
    def test_unconfirmed_ranges_stay_pending(self, raw):
        start, end, status = split_date_range(raw)
        assert (start, end) == ("", "")
        assert status == "待核"

    def test_period_expands_to_month_bounds(self):
        period = parse_period("2026-06~2026-08")
        assert period is not None
        assert period[0].isoformat() == "2026-06-01"
        assert period[1].isoformat() == "2026-08-31"


class TestMigration:
    def test_migration_is_idempotent(self):
        before = client.get("/api/research_voyage?size=50").json()["items"]
        first = client.post("/api/research_voyage/migrate-dates").json()
        assert first["ok"] is True
        second = client.post("/api/research_voyage/migrate-dates").json()
        assert second["ok"] is True
        after = client.get("/api/research_voyage?size=50").json()["items"]
        assert before == after

    def test_confirmed_legacy_gets_explicit_dates(self):
        row = _voyage(1)
        assert row["起始日期"] == "2026-08-01"
        assert row["结束日期"] == "2026-08-15"
        assert row["日期状态"] == "已确认"

    def test_ambiguous_legacy_keeps_raw_text(self):
        row = _voyage(7)
        assert row["起始日期"] == ""
        assert row["结束日期"] == ""
        assert row["日期状态"] == "待核"
        assert "上旬" in row["日期原文"]
        assert row["起止日期"] == row["日期原文"]


class TestCreateValidation:
    def test_two_dates_created(self):
        resp = client.post("/api/research_voyage", json={"values": {
            "航次编号": "VOY-NEW-1", "调查海域": "黄海",
            "起始日期": "2026-06-01", "结束日期": "2026-06-30",
        }})
        data = resp.json()
        assert data["ok"] is True, data["message"]
        assert data["entry"]["起始日期"] == "2026-06-01"
        assert data["entry"]["结束日期"] == "2026-06-30"
        assert data["entry"]["日期状态"] == "已确认"

    def test_end_before_start_rejected(self):
        resp = client.post("/api/research_voyage", json={"values": {
            "航次编号": "VOY-NEW-2", "调查海域": "黄海",
            "起始日期": "2026-06-30", "结束日期": "2026-06-01",
        }})
        data = resp.json()
        assert data["ok"] is False
        assert "不得早于" in data["message"]

    def test_invalid_date_rejected(self):
        resp = client.post("/api/research_voyage", json={"values": {
            "航次编号": "VOY-NEW-3", "调查海域": "黄海", "起始日期": "六月上旬",
        }})
        assert resp.json()["ok"] is False

    def test_legacy_create_marks_pending(self):
        resp = client.post("/api/research_voyage", json={"values": {
            "航次编号": "VOY-NEW-4", "调查海域": "渤海", "起止日期": "2026年6月上旬",
        }})
        entry = resp.json()["entry"]
        assert entry["日期状态"] == "待核"
        assert entry["日期原文"] == "2026年6月上旬"
        assert entry["起始日期"] == ""


class TestClosureIdempotency:
    def test_repeat_completion_single_active_closure(self):
        complete = lambda: client.post("/api/research_voyage/5/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-07-01", "结束日期": "2026-07-15"}})
        first = complete().json()
        second = complete().json()
        assert first["data"]["closure"]["结案编号"] == second["data"]["closure"]["结案编号"]

        payload = client.get("/api/research_voyage/5/closures").json()
        assert len(payload["history"]) == 1
        assert payload["active"]["结案状态"] == "有效"
        assert len(payload["receipts"]) >= 2
        assert all(item["已受理"] for item in payload["receipts"])

    def test_receipts_survive_resend(self):
        client.post("/api/research_voyage/5/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-07-01", "结束日期": "2026-07-15"}})
        receipts = client.get(
            "/api/closures/receipts", params={"voyage_no": "VOY-2026005"}).json()["items"]
        assert receipts
        assert any("沿用原结案" in item["结果"] for item in receipts)


class TestResendAfterFormatSwitch:
    """旧格式提交未确认，切到新版两个日期后重发。"""

    def _create(self, voyage_no: str) -> int:
        resp = client.post("/api/research_voyage", json={"values": {
            "航次编号": voyage_no, "调查海域": "黄海", "起止日期": "2026年6月上旬",
        }})
        return resp.json()["entry"]["id"]

    def test_resend_reports_previous_acceptance_and_needs_dates(self):
        entry_id = self._create("VOY-SWITCH-1")
        first = client.post(f"/api/research_voyage/{entry_id}/actions", json={
            "action": "完成航次", "values": {}}).json()
        assert first["ok"] is True
        assert first["data"]["needs_dates"] is True
        assert first["data"]["receipt"]["已受理"] is True

        second = client.post(f"/api/research_voyage/{entry_id}/actions", json={
            "action": "完成航次",
            "values": {"起始日期": "2026-06-02", "结束日期": "2026-06-09"}}).json()
        assert second["ok"] is True
        receipt = second["data"]["receipt"]
        assert receipt["已受理"] is True
        assert "补录日期后继续受理" in receipt["结果"]
        assert second["data"]["closure"]["结案编号"] == first["data"]["closure"]["结案编号"]
        assert second["data"]["closure"]["日期状态"] == "已确认"

    def test_resend_without_dates_asks_for_dates(self):
        entry_id = self._create("VOY-SWITCH-2")
        client.post(f"/api/research_voyage/{entry_id}/actions", json={
            "action": "完成航次", "values": {}})
        again = client.post(f"/api/research_voyage/{entry_id}/actions", json={
            "action": "完成航次", "values": {}}).json()
        assert again["data"]["needs_dates"] is True
        assert "补录" in again["message"] or "日期" in again["message"]

    def test_same_voyage_number_keeps_single_active_closure(self):
        first_id = self._create("VOY-SWITCH-3")
        second_id = client.post("/api/research_voyage", json={"values": {
            "航次编号": "VOY-SWITCH-3", "调查海域": "黄海",
            "起始日期": "2026-06-02", "结束日期": "2026-06-09",
        }}).json()["entry"]["id"]
        a = client.post(f"/api/research_voyage/{first_id}/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-06-02", "结束日期": "2026-06-09"}}).json()
        b = client.post(f"/api/research_voyage/{second_id}/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-06-02", "结束日期": "2026-06-09"}}).json()
        assert a["data"]["closure"]["结案编号"] == b["data"]["closure"]["结案编号"]
        assert b["data"]["created"] is False


class TestReportMaterials:
    def test_boundary_end_date_included(self):
        """6 月 30 日结束的航次要能出现在六月报告周期里。"""
        client.post("/api/research_voyage/6/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-06-16", "结束日期": "2026-06-30"}})
        payload = client.get("/api/assessment_report/4/materials").json()
        ids = {item["航次编号"] for item in payload["confirmed"]}
        assert "VOY-2026006" in ids
        assert payload["period_range"] == "2026-06-01~2026-08-31"

    def test_period_boundary_days_both_sides(self):
        for voyage_no, start, end in (
            ("VOY-BOUND-1", "2026-05-15", "2026-06-01"),
            ("VOY-BOUND-2", "2026-06-30", "2026-07-02"),
        ):
            client.post("/api/research_voyage", json={"values": {
                "航次编号": voyage_no, "调查海域": "黄海",
                "起始日期": start, "结束日期": end,
            }})
        rows = client.get("/api/research_voyage", params={
            "报告周期": "2026-06"}).json()["items"]
        numbers = {row["航次编号"] for row in rows}
        assert "VOY-BOUND-1" in numbers, "结束日恰为周期首日的航次应入选"
        assert "VOY-BOUND-2" in numbers, "起始日恰为周期末日的航次应入选"

    def test_pending_closure_not_selectable(self):
        payload = client.get("/api/assessment_report/4/materials").json()
        pending = {item["结案编号"] for item in payload["pending"]}
        assert pending
        resp = client.post("/api/assessment_report/4/actions", json={
            "action": "选用结案材料", "values": {"结案编号": sorted(pending)}})
        data = resp.json()
        assert data["ok"] is False
        assert "待核" in data["message"]

    def test_selected_material_applied_to_report(self):
        complete = client.post("/api/research_voyage/6/actions", json={
            "action": "完成航次", "values": {"起始日期": "2026-06-16", "结束日期": "2026-06-30"}}).json()
        closure = complete["data"]["closure"]
        resp = client.post("/api/assessment_report/4/actions", json={
            "action": "选用结案材料", "values": {"closure_ids": [closure["id"]]}})
        data = resp.json()
        assert data["ok"] is True, data["message"]
        refs = data["entry"]["引用航次"]
        assert any(item["航次编号"] == "VOY-2026006" for item in refs)
        assert closure["id"] in data["entry"]["引用结案"]


class TestPublishedReportTraceability:
    def test_old_report_keeps_original_text(self):
        row = client.get("/api/assessment_report/6").json()
        refs = row["引用航次"]
        assert refs and refs[0]["日期原文"] == "2026年6月上旬"
        assert refs[0]["日期状态"] == "待核"

    def test_report_period_filter_keeps_boundary(self):
        rows = client.get("/api/assessment_report", params={"监测周期": "2026-06"}).json()["items"]
        assert all("2026" in str(row["监测周期"]) for row in rows)
        titles = {row["报告标题"] for row in rows}
        assert "渤海2026年初夏环境质量评价" in titles
