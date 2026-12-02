import pytest
from fastapi.testclient import TestClient

from lost_shelf.app.service import claim_detail, item_detail, report_detail, workbench
from lost_shelf.iface import web
from lost_shelf.iface.config import PRODUCT


@pytest.fixture()
def client():
    return TestClient(web.app, follow_redirects=False)


def test_landing_shelf_and_workbench_are_seeded(client):
    landing = client.get("/")
    assert landing.status_code == 200
    assert 'href="/app/items/F-001"' not in landing.text
    shelf = client.get("/shelf")
    assert shelf.status_code == 200
    assert "A-01" in shelf.text
    assert "橙色小猫贴纸" not in shelf.text
    assert "138****0201" not in shelf.text

    workbench_page = client.get("/app")
    assert workbench_page.status_code == 200
    assert "待认领柜格" in workbench_page.text
    counts = workbench()["counts"]
    assert counts["active"] == 7 and counts["slots"] == 12 and counts["pending_candidates"] == 5


def test_detail_matches_private_panel_and_claims(client):
    assert client.get("/app/items/F-002").status_code == 200
    matches = client.get("/app/reports/L-001/matches")
    assert matches.status_code == 200
    assert "橙色小猫贴纸" in matches.text
    assert "仅工作人员可见" in matches.text
    assert "M-002" in matches.text
    assert client.get("/app/candidates/M-002/handover").status_code == 200
    receipt = client.get("/app/claims/CL-2026-001")
    assert receipt.status_code == 200
    assert "交割单号" in receipt.text and "物品编号" in receipt.text
    assert "<b>记录</b>" not in receipt.text
    assert client.get("/app/claims/CL-2026-001/receipt.md").status_code == 200


def test_full_verify_and_handover_flow_closes_item_and_report(client):
    response = client.post(
        "/app/candidates/M-002/verify",
        data={
            "base_revision": "1",
            "result": "match",
            "note": "橙色小猫贴纸位置一致",
        },
    )
    assert response.status_code == 303, response.text
    candidate = client.get("/app/reports/L-001/matches")
    assert "记录交割" in candidate.text

    response = client.post(
        "/app/candidates/M-002/handover",
        data={
            "base_revision": "2",
            "handover_to": "林岚",
            "handover_by": "小米",
            "note": "本人领取",
        },
    )
    assert response.status_code == 303, response.text
    claim_url = response.headers["location"]
    assert claim_url.startswith("/app/claims/")
    claim = claim_detail(claim_url.rsplit("/", 1)[-1])
    assert claim["receipt_no"] == "LS-2026-002"
    assert item_detail("F-002")["status"] == "returned"
    assert report_detail("L-001")["report"]["status"] == "closed"

    again = client.post(
        "/app/candidates/M-002/handover",
        data={
            "base_revision": "2",
            "handover_to": "林岚",
            "handover_by": "小米",
            "note": "",
        },
    )
    assert again.status_code == 409


def test_item_create_and_stale_update_returns_409(client):
    response = client.post(
        "/app/items",
        data={
            "slot_id": "B-03",
            "category": "雨伞",
            "color": "藏青",
            "public_note": "藏青长柄伞",
            "found_at": "2026-12-01T09:00:00+08:00",
            "found_place": "二楼走廊",
            "private_feature": "伞尖有白色划痕",
            "finder_name": "前台",
        },
    )
    assert response.status_code == 303, response.text
    item_url = response.headers["location"]
    item_id = item_url.rsplit("/", 1)[-1]
    assert client.get(item_url).status_code == 200

    stale = client.post(
        f"/app/items/{item_id}",
        data={
            "slot_id": "B-03",
            "category": "雨伞",
            "color": "藏青",
            "public_note": "藏青长柄伞",
            "found_at": "2026-12-01T09:00:00+08:00",
            "found_place": "二楼走廊",
            "private_feature": "伞尖有白色划痕",
            "finder_name": "前台",
            "base_revision": "0",
        },
    )
    assert stale.status_code == 409
    assert "已经被另一次操作改过" in stale.text


def test_report_create_generates_public_candidates(client):
    response = client.post(
        "/app/reports",
        data={
            "reporter_name": "罗总",
            "reporter_contact": "138****0201",
            "category": "钥匙",
            "color": "银色",
            "place": "阅览室入口",
            "window_start": "2026-11-27T15:30:00+08:00",
            "window_end": "2026-11-27T16:30:00+08:00",
            "private_feature": "绿色小鱼挂件",
        },
    )
    assert response.status_code == 303, response.text
    report_id = response.headers["location"].rsplit("/", 1)[-1]
    detail = report_detail(report_id)
    assert detail["report"]["status"] == "open"
    assert any(row["item_id"] == "F-005" for row in detail["candidates"])


def test_exports_page_and_files_are_real(client):
    response = client.get("/app/exports")
    assert response.status_code == 200
    assert "unclaimed.csv" in response.text
    assert "<built-in method" not in response.text
    assert "8" in response.text
    for name in ("unclaimed.csv", "matches.csv", "handovers.csv", "check.json", "SHA256SUMS.txt"):
        assert (web.EXPORT_DIR / name).is_file(), name
    assert (web.EXPORT_DIR / "lost-shelf-pack.zip").is_file()


def test_legacy_route_still_accepts_old_csv(client):
    response = client.post("/app/run", data=PRODUCT["legacy_sample"])
    assert response.status_code == 303, response.text
    url = response.headers["location"]
    assert client.get(url).status_code == 200
    assert client.get(url + ".csv").status_code == 200
    assert client.get(url + ".md").status_code == 200


def test_item_new_preselects_slot_and_404_page(client):
    page = client.get("/app/items/new?slot=A-01")
    assert page.status_code == 200
    assert 'value="A-01" selected' in page.text
    missing = client.get("/nope")
    assert missing.status_code == 404
    assert "这个柜格或页面不存在" in missing.text
