"""AI 失物匹配复核：上下文隔离、风险下限、工具轨迹与 Web 存取/冲突/导出。"""

import json
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from lost_shelf.adapters.db import ReviewConflict, store
from lost_shelf.app.ai_review import build_context, run_review
from lost_shelf.app.service import report_detail
from lost_shelf.iface import web
from lost_shelf.iface.settings_store import SettingsStore


def _fp() -> str:
    from lost_shelf.iface import web
    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


class FakeReviewModel:
    """按上下文驱动规划；不触网，返回符合约定的判断/解释/备忘录。"""

    def plan_trace(self, context: dict, history: list[dict]) -> dict:
        tools = [step["tool"] for step in history]
        if "pending_candidates" not in tools and context["counts"]["pending"]:
            return {"action": "pending_candidates", "args": {}, "reason": "有待核验候选"}
        if "candidate_context" not in tools and context["pending"]:
            first = context["pending"][0]
            return {
                "action": "candidate_context",
                "args": {"candidate_id": first["candidate_id"]},
                "reason": "核对一条候选",
            }
        if "handover_basis" not in tools:
            return {"action": "handover_basis", "args": {}, "reason": "核对交割依据"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context: dict, history: list[dict]) -> dict:
        counts = context["counts"]
        severity = "high" if counts["mismatch"] else "medium" if counts["pending"] else "none"
        categories = []
        if counts["pending"]:
            categories.append("待核验")
        if counts["mismatch"]:
            categories.append("特征不符")
        return {
            "severity": severity,
            "categories": categories,
            "rationale": f"{counts['pending']} 个待核验，{counts['mismatch']} 个特征不符。",
            "citations": [
                {"source": "summary", "label": "报告摘要", "value": context["report"]["category"]},
                {"source": "metric:待核验", "label": "待核验", "value": str(counts["pending"])},
            ],
            "uncertainties": [],
        }

    def explain_trace(self, context: dict, history: list[dict], judgment: dict) -> dict:
        return {
            "summary": "按公开特征与私有核验结论复核本次匹配。",
            "points": ["领域层已统计候选数量、已核验、待核验和特征不符。"],
            "citations": [{"source": "summary", "label": "报告摘要", "value": context["report"]["category"]}],
            "uncertainty": "",
        }

    def generate_memo(self, context: dict, history: list[dict], judgment: dict, explanation: dict) -> dict:
        return {
            "title": f"匹配处置备忘录 · {context['report']['id']}",
            "body": "当前匹配状态见候选清单。\n交割前先完成私有特征核验。",
            "citations": [],
        }


def test_context_excludes_private_feature_and_contact():
    context = build_context(report_detail("L-004"))
    serialized = json.dumps(context, ensure_ascii=False)
    assert "private_feature" not in serialized
    assert "reporter_contact" not in serialized
    assert "139" not in serialized
    assert context["counts"]["total"] == 2
    assert context["counts"]["pending"] == 2
    assert context["counts"]["mismatch"] == 0
    for candidate in context["candidates"]:
        assert "private_feature" not in candidate


def test_problem_branch_floor_medium_and_trace_reads_tools():
    result = run_review(report_detail("L-004"), FakeReviewModel(), "fake-model")
    assert result["judgment"]["severity"] == "medium"
    tools = [step["tool"] for step in result["tool_trace"]]
    assert tools[0] == "report_context"
    assert "pending_candidates" in tools
    assert "candidate_context" in tools
    assert "handover_basis" in tools
    assert result["stop_reason"] == "finished"
    assert "核验边界" in result["memo"]["body"]
    assert result["counts"]["problems"] == 2


def test_clean_branch_stays_none():
    result = run_review(report_detail("L-003"), FakeReviewModel(), "fake-model")
    assert result["judgment"]["severity"] == "none"
    assert result["counts"]["problems"] == 0
    assert result["judgment"]["citations"]


def _client(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / "settings.json")
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FakeReviewModel())
    return TestClient(web.app, follow_redirects=False)


def test_web_review_flow_save_conflict_recover_and_export(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    consent = client.get("/app/reports/L-004/review")
    assert consent.status_code == 200
    assert "开始 AI 复核" in consent.text

    launched = client.post("/app/reports/L-004/review", data={"confirm": "yes", "config_fingerprint": _fp()})
    assert launched.status_code == 303, launched.text
    review_id = launched.headers["location"].rsplit("/", 1)[-1]

    page = client.get(f"/app/reviews/{review_id}")
    assert page.status_code == 200
    assert "匹配处置备忘录" in page.text
    assert "待核验" in page.text

    saved = client.post(f"/app/reviews/{review_id}/memo", data={"revision": "1", "memo_body": "已核对的备忘录正文。"})
    assert saved.status_code == 200, saved.text
    assert "备忘录已保存" in saved.text

    stale = client.post(f"/app/reviews/{review_id}/memo", data={"revision": "1", "memo_body": "保留输入的冲突正文。"})
    assert stale.status_code == 409
    assert "保留输入的冲突正文。" in stale.text
    assert "第 2 版" in stale.text

    recovered = client.post(
        f"/app/reviews/{review_id}/memo", data={"revision": "2", "memo_body": "恢复后重新保存的正文。"}
    )
    assert recovered.status_code == 200

    markdown = client.get(f"/app/reviews/{review_id}.md")
    assert markdown.status_code == 200
    assert "匹配处置备忘录" in markdown.text
    assert "恢复后重新保存的正文。" in markdown.text
    assert "L-004" in markdown.text


class ObservationPlanner(FakeReviewModel):
    """同一个决策器，只读上一步工具 observation 决定下一步。"""

    def plan_trace(self, context: dict, history: list[dict]) -> dict:
        observation = history[-1].get("result") or {}
        counts = observation.get("counts") or {}
        if counts.get("pending"):
            return {"action": "pending_candidates", "args": {}, "reason": "先看候选"}
        return {"action": "finish", "args": {}, "reason": "没有待核验候选"}


def test_same_planner_changes_action_when_observation_changes():
    pending = run_review(report_detail("L-004"), ObservationPlanner(), "fake-model")
    clean = run_review(report_detail("L-003"), ObservationPlanner(), "fake-model")
    pending_tools = [step["tool"] for step in pending["tool_trace"]]
    clean_tools = [step["tool"] for step in clean["tool_trace"]]
    assert pending_tools[:2] == ["report_context", "pending_candidates"]
    assert clean_tools[:2] == ["report_context", "finish"]
    assert pending_tools != clean_tools


class FeedbackModel(FakeReviewModel):
    """同一报告里按上一步工具的真实返回或错误改选动作。"""

    def plan_trace(self, context, history):
        last = history[-1]
        if last["tool"] == "report_context":
            return {"action": "pending_candidates", "args": {}, "reason": "先读待处理候选"}
        if last["tool"] == "pending_candidates":
            if last.get("error"):
                return {"action": "handover_basis", "args": {}, "reason": "候选清单读取失败，改看交割依据"}
            pending = last.get("result", {}).get("pending") or []
            if pending:
                return {
                    "action": "candidate_context",
                    "args": {"candidate_id": pending[0]["candidate_id"]},
                    "reason": "读到待处理候选，核对第一个",
                }
            return {"action": "handover_basis", "args": {}, "reason": "工具返回无待处理候选，改看交割依据"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}


def test_same_planner_branches_on_controlled_tool_result(monkeypatch):
    import lost_shelf.app.ai_review as review_mod

    detail = report_detail("L-004")
    real = review_mod.execute_tool
    mode = {"value": "dirty"}

    def controlled(name, args, context):
        if name == "pending_candidates":
            if mode["value"] == "error":
                raise review_mod.ReviewError("候选清单暂时不可读")
            if mode["value"] == "clean":
                return {"pending": [], "count": 0, "summary": "没有待处理候选。"}
        return real(name, args, context)

    monkeypatch.setattr(review_mod, "execute_tool", controlled)
    model = FeedbackModel()

    dirty = run_review(detail, model, "fake-model")
    assert dirty["tool_trace"][1]["tool"] == "pending_candidates"
    assert dirty["tool_trace"][2]["tool"] == "candidate_context"
    assert (
        dirty["tool_trace"][2]["args"]["candidate_id"] == dirty["tool_trace"][1]["result"]["pending"][0]["candidate_id"]
    )

    mode["value"] = "clean"
    clean = run_review(detail, model, "fake-model")
    assert clean["tool_trace"][1]["result"]["count"] == 0
    assert clean["tool_trace"][2]["tool"] == "handover_basis"

    mode["value"] = "error"
    failed = run_review(detail, model, "fake-model")
    assert "不可读" in failed["tool_trace"][1]["error"]
    assert failed["tool_trace"][2]["tool"] == "handover_basis"

def test_concurrent_memo_save_same_revision_only_one_wins():
    review_id = store.save_review({"source_report_id": "r", "memo": {"title": "t", "body": "b"}})

    def save(body: str) -> str:
        try:
            store.update_review(review_id, 1, body, "2026-12-03T00:00:00+00:00")
            return "ok"
        except ReviewConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["first", "second"]))
    assert sorted(results) == ["conflict", "ok"]
    latest = store.get_review(review_id)
    assert latest is not None
    assert latest["revision"] == 2
    assert latest["result"]["memo"]["body"] in ("first", "second")
