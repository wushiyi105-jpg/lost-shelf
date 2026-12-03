import re

from fastapi.testclient import TestClient

from lost_shelf.iface import web
from lost_shelf.iface.settings_store import SettingsStore
from lost_shelf.ports.model_client import ModelError


def _fp() -> str:
    from lost_shelf.iface import web
    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


class FakeModel:
    def __init__(self, fields):
        self.fields = fields
        self.seen: list[str] = []

    def propose_fields(self, text: str):
        self.seen.append(text)
        assert text.strip()
        return {"fields": {k: str(v) for k, v in self.fields.items()}}

    def test_connection(self):
        return None


class FailingModel:
    def propose_fields(self, text: str):
        raise ModelError("timeout", "模型请求超过 20 秒")

    def test_connection(self):
        raise ModelError("http", "Key 无效或没有权限")


def _store(tmp_path):
    return SettingsStore(tmp_path / "settings.json")


def test_settings_save_encrypts_key_without_calling_model(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)

    def should_not_call(config):
        raise AssertionError("保存配置不应请求模型")

    monkeypatch.setattr(web, "build_model_client", should_not_call)
    client = TestClient(web.app, follow_redirects=False)
    response = client.post(
        "/app/settings/ai",
        data={
            "base_url": "https://example.com/v1",
            "model": "fake-model",
            "api_key": "sk-test-1234",
        },
    )
    assert response.status_code == 303
    raw = (tmp_path / "settings.json").read_text("utf-8")
    assert "sk-test-1234" not in raw
    assert store.ai_view()["key_mask"].endswith("1234")
    assert "••••1234" in client.get("/app/settings/ai").text


def test_model_failure_keeps_text_and_writes_no_draft(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FailingModel())
    client = TestClient(web.app)
    text = "这是一段不能丢的原文"
    preview = client.post("/app/assistant/preview", data={"text": text})
    assert preview.status_code == 200
    assert text in preview.text
    response = client.post("/app/assistant", data={"public_text": text, "confirm": "yes", "config_fingerprint": _fp()})
    assert response.status_code == 200
    assert text in response.text
    assert "模型请求超过 20 秒" in response.text
    assert "带入失物报告表单" not in response.text


def test_unconfigured_assistant_does_not_pretend_to_use_ai(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)
    client = TestClient(web.app)
    text = "没有模型也不能假装成功"
    preview = client.post("/app/assistant/preview", data={"text": text})
    assert preview.status_code == 200
    response = client.post("/app/assistant", data={"public_text": text, "confirm": "yes", "config_fingerprint": _fp()})
    assert response.status_code == 200
    assert "尚未保存完整的 Base URL" in response.text
    assert text in response.text
    assert "带入失物报告表单" not in response.text


def test_preview_withholds_private_contact_and_confirmed_payload_is_public_only(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    capture = FakeModel(
        {
            "category": "雨伞",
            "color": "黑色",
            "place": "一楼前台",
            "window_start": "2026-11-28T17:00:00+08:00",
            "window_end": "2026-11-28T18:00:00+08:00",
            "public_note": "黑色折叠伞，短柄",
        }
    )
    monkeypatch.setattr(web, "build_model_client", lambda config: capture)
    client = TestClient(web.app)
    text = (
        "11 月 28 日下午五点多，我在一楼前台落下一把黑色折叠伞。"
        "联系电话 13800138000，邮箱 lin@example.com。私有特征：伞柄有橙色小猫贴纸"
    )
    preview = client.post(
        "/app/assistant/preview",
        data={
            "text": text,
            "private_feature": "伞柄有橙色小猫贴纸",
            "contact": "13800138000",
        },
    )
    assert preview.status_code == 200
    assert "将发送给模型的公开文本" in preview.text
    assert "[已隐去手机号]" in preview.text
    assert "[已隐去邮箱]" in preview.text
    assert "私有特征 1 段（仅本机，不发送）" in preview.text
    assert "联系方式 1 项（仅本机，不发送）" in preview.text
    assert capture.seen == []
    assert "橙色小猫贴纸" not in preview.text.split("将发送给模型的公开文本", 1)[1].split("未发送：", 1)[0]

    confirmed = client.post(
        "/app/assistant",
        data={
            "public_text": text,
            "private_feature": "伞柄有橙色小猫贴纸",
            "contact": "13800138000",
            "confirm": "yes", "config_fingerprint": _fp(),
        },
    )
    assert confirmed.status_code == 200
    assert capture.seen
    sent = capture.seen[0]
    assert "13800138000" not in sent
    assert "lin@example.com" not in sent
    assert "橙色小猫贴纸" not in sent
    assert "[已隐去手机号]" in sent
    assert "[已隐去邮箱]" in sent
    assert "带入失物报告表单" in confirmed.text


def test_assistant_requires_confirmation_before_model_call(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    capture = FakeModel({"category": "雨伞"})
    monkeypatch.setattr(web, "build_model_client", lambda config: capture)
    client = TestClient(web.app)
    response = client.post(
        "/app/assistant",
        data={
            "public_text": "11 月 28 日下午五点，一楼前台黑色折叠伞",
            "confirm": "",
        },
    )
    assert response.status_code == 200
    assert "请先核对公开内容并勾选确认" in response.text
    assert capture.seen == []


def test_settings_save_persists_after_redirect(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)
    client = TestClient(web.app, follow_redirects=False)
    response = client.post("/app/settings", data={"display_name": "前台值班", "unit": "件"})
    assert response.status_code == 303
    assert response.headers["location"] == "/app/settings?saved=1"
    saved = client.get("/app/settings?saved=1")
    assert "设置已保存。" in saved.text
    assert 'value="前台值班"' in saved.text
    refreshed = client.get("/app/settings")
    assert "设置已保存。" not in refreshed.text
    assert 'value="前台值班"' in refreshed.text


def test_draft_applies_to_report_form_and_can_be_saved(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(
        web,
        "build_model_client",
        lambda config: FakeModel(
            {
                "category": "雨伞",
                "color": "黑色",
                "place": "一楼前台",
                "window_start": "2026-11-28T17:00:00+08:00",
                "window_end": "2026-11-28T18:00:00+08:00",
                "public_note": "黑色折叠伞，短柄",
            }
        ),
    )
    client = TestClient(web.app, follow_redirects=False)
    text = "11 月 28 日下午五点多，一楼前台落下一把黑色折叠伞"
    preview = client.post("/app/assistant/preview", data={"text": text})
    assert preview.status_code == 200
    response = client.post("/app/assistant", data={"public_text": text, "confirm": "yes", "config_fingerprint": _fp()})
    assert response.status_code == 200
    assert "待确认" in response.text
    match = re.search(r"/app/reports/new\?draft=([A-Za-z0-9_-]+)", response.text)
    assert match, response.text
    filled = client.get(f"/app/reports/new?draft={match.group(1)}")
    assert filled.status_code == 200
    assert "黑色折叠伞，短柄" in filled.text

    saved = client.post(
        "/app/reports",
        data={
            "reporter_name": "林岚",
            "reporter_contact": "138****0201",
            "category": "雨伞",
            "color": "黑色",
            "place": "一楼前台",
            "window_start": "2026-11-28T17:00:00+08:00",
            "window_end": "2026-11-28T18:00:00+08:00",
            "private_feature": "橙色小猫贴纸",
        },
    )
    assert saved.status_code == 303


def test_test_connection_marks_failure_without_leaking_key(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FailingModel())
    client = TestClient(web.app)
    response = client.post("/app/settings/ai/test")
    assert response.status_code == 200
    assert "Key 无效或没有权限" in response.text
    assert "sk-test-1234" not in response.text
    assert store.ai_view()["verified"] is False
