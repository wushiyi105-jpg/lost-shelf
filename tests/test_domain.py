import json

import pytest

from lost_shelf.domain._base import DomainError
from lost_shelf.domain.reconcile import run
from lost_shelf.domain.shelf import (
    build_match_view,
    handover_block_reason,
    item_public_view,
    parse_dt,
    private_verdict,
    public_match,
)
from lost_shelf.iface.config import PRODUCT


def test_product_points_at_lost_shelf_v014():
    assert PRODUCT["version"] == "0.1.10"
    assert PRODUCT["layout"] == "lockers"
    assert "private_feature" not in {field["name"] for field in PRODUCT["fields"]}


def test_naive_iso_time_is_read_as_local_china_time():
    parsed = parse_dt("2026-11-28T17:00")
    assert parsed.utcoffset().total_seconds() == 8 * 3600
    assert parsed.hour == 17


def test_public_match_requires_category_and_color():
    item = {
        "category": "雨伞",
        "color": "黑色",
        "found_place": "一楼前台",
        "found_at": "2026-11-28T17:35:00+08:00",
    }
    report = {
        "category": "雨伞",
        "color": "黑",
        "place": "前台",
        "window_start": "2026-11-28T17:00:00+08:00",
        "window_end": "2026-11-28T18:00:00+08:00",
    }
    summary = public_match(item, report)
    assert summary["eligible"] is True
    assert summary["time_ok"] is True
    assert "类别" in summary["shared"]
    assert "颜色" in summary["shared"]

    assert public_match({"category": "雨伞", "color": "蓝色"}, report)["eligible"] is False
    assert public_match({"category": "保温杯", "color": "黑色"}, report)["eligible"] is False


def test_private_verdict_never_auto_passes_empty_features():
    assert private_verdict({"private_feature": "伞柄有橙色小猫贴纸"}, {"private_feature": "橙色小猫贴纸"}) == "match"
    assert private_verdict({"private_feature": "伞柄无贴纸"}, {"private_feature": "伞柄有橙色小猫贴纸"}) == "mismatch"
    assert private_verdict({"private_feature": ""}, {"private_feature": "有贴纸"}) == "pending"


def test_public_view_has_no_private_or_contact_fields():
    view = item_public_view(
        {
            "id": "F-001",
            "slot_id": "A-01",
            "zone": "A 区 · 前台",
            "category": "雨伞",
            "color": "黑色",
            "public_note": "黑色折叠伞，短柄",
            "found_at": "2026-11-28T17:35:00+08:00",
            "found_place": "一楼前台",
            "status": "stored",
            "private_feature": "伞柄无贴纸",
            "finder_name": "林岚",
        }
    )
    assert view["id"] == "F-001"
    assert "private_feature" not in view
    assert "finder_name" not in view
    assert "伞柄无贴纸" not in json.dumps(view, ensure_ascii=False)


def test_handover_blocks_until_private_verification_and_reservation_is_clear():
    report = {"id": "L-001", "status": "ready"}
    candidate = {"status": "open", "private_result": "pending"}
    assert "私有特征" in (handover_block_reason({"status": "stored"}, report, candidate) or "")

    candidate = {"status": "verified", "private_result": "match"}
    assert handover_block_reason({"status": "stored"}, report, candidate) is None
    assert "另一份报告" in (
        handover_block_reason(
            {"status": "reserved", "reserved_for": "L-002"},
            report,
            candidate,
        )
        or ""
    )
    assert "已经交割" in (handover_block_reason({"status": "returned"}, report, candidate) or "")


def test_build_match_view_counts_verified_and_open():
    report = {"id": "L-001"}
    candidates = [
        {"id": "M-1", "status": "verified", "private_result": "match", "public_summary": {"shared": ["类别"]}},
        {"id": "M-2", "status": "open", "private_result": "pending", "public_summary": {"shared": ["颜色"]}},
    ]
    view = build_match_view(report, candidates)
    assert view["verified_count"] == 1
    assert view["pending_count"] == 1
    assert view["can_handover"] is True


def test_legacy_sample_still_runs_and_rejects_empty_input():
    result = run(PRODUCT["legacy_sample"])
    assert result["sections"]
    assert result["artifact"]["content"]
    assert "3 个候选" in json.dumps(result, ensure_ascii=False)
    with pytest.raises(DomainError, match="为空"):
        run({"{first}": ""})
