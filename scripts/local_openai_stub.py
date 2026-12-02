"""Local OpenAI-compatible test double for Lost Shelf v0.1.4 evidence only.

It is NOT a language model. It exercises the real HTTP adapter, tool planning,
judgment, explanation, memo save and revision-conflict paths without a key.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _review_response(system: str, payload: dict) -> dict | None:
    if "Lost Shelf 复核规划" in system:
        history = payload.get("history") or []
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        tools = [step.get("tool") for step in history]
        if "pending_candidates" not in tools and counts.get("pending", 0):
            action = "pending_candidates"
            args: dict[str, object] = {}
        elif "candidate_context" not in tools and context.get("pending"):
            first = context["pending"][0]
            action = "candidate_context"
            args = {"candidate_id": first["candidate_id"]}
        elif "handover_basis" not in tools:
            action = "handover_basis"
            args = {}
        else:
            action = "finish"
            args = {}
        return {"action": action, "args": args, "reason": "根据上一步真实返回继续"}

    if "Lost Shelf 复核判断" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        severity = "high" if counts.get("mismatch") else "medium" if counts.get("pending") else "none"
        first = (context.get("pending") or context.get("mismatch") or [{}])[0]
        source = (
            f"candidate:{first.get('candidate_id', '')}.public_note"
            if first.get("candidate_id")
            else "metric:待核验"
        )
        return {
            "severity": severity,
            "categories": ["待核验" if counts.get("pending") else "特征不符" if counts.get("mismatch") else "匹配内"],
            "rationale": (
                f"候选共 {counts.get('total', 0)} 个，已核验 {counts.get('verified', 0)}，"
                f"待核验 {counts.get('pending', 0)}，特征不符 {counts.get('mismatch', 0)}；"
                + (
                    "存在待核验或不符候选，未完成私有核验前不要按本次报告交割。"
                    if counts.get("problems", 0)
                    else "候选已完成私有核验，可进入交割前置条件复核。"
                )
            ),
            "citations": [
                {"source": "summary", "label": "报告摘要", "value": context.get("report", {}).get("category", "")},
                {"source": "metric:待核验", "label": "待核验", "value": str(counts.get("pending", 0))},
                {"source": source, "label": "候选公开描述"},
                {"source": "tool:2", "label": "待处理候选工具"},
            ],
            "uncertainties": ["私有特征是否一致以柜台当面核验为准"],
        }

    if "Lost Shelf 复核解释" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        return {
            "summary": "匹配状态由领域层按公开特征与私有核验结论计算；待核验候选先当面核对，不符候选排除。",
            "points": [
                f"候选 {counts.get('total', 0)} 个，已核验 {counts.get('verified', 0)}，"
                f"待核验 {counts.get('pending', 0)}，特征不符 {counts.get('mismatch', 0)}。",
                "交割前先完成私有特征核验；核验一致并通过前置条件复核后才可登记交割。",
            ],
            "citations": [{"source": "summary", "label": "报告摘要", "value": context.get("report", {}).get("category", "")}],
            "uncertainty": "",
        }

    if "Lost Shelf 处置备忘录生成" in system:
        context = payload.get("context") or {}
        counts = context.get("counts") or {}
        return {
            "title": "匹配处置备忘录（草稿）",
            "body": (
                f"一、当前匹配状态：候选 {counts.get('total', 0)} 个，已核验 {counts.get('verified', 0)}，"
                f"待核验 {counts.get('pending', 0)}，特征不符 {counts.get('mismatch', 0)}。\n"
                "二、交割前必须先处理：待核验候选由工作人员当面核对私有特征；不符候选排除并保留在柜。\n"
                "三、交接给下一班柜台：跟进未完成核验的候选，核验一致后再走交割前置条件复核。\n"
                "四、边界：只核对本次已登记的公开信息与私有核验结论，不判断物品归属真伪。"
            ),
            "citations": [{"source": "metric:待核验", "label": "待核验"}],
        }
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "LostShelfLocalStub/0.0"
    log_path: Path | None = None

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
            messages = payload.get("messages") or []
            system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
            user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        except (json.JSONDecodeError, AttributeError):
            self.send_error(400, "bad json")
            return
        if "只回复 ok" in user:
            content = "ok"
        else:
            try:
                review = _review_response(system, json.loads(user))
            except (json.JSONDecodeError, AttributeError):
                review = None
            content = json.dumps(
                review if review is not None else {"fields": {}, "missing": [], "notes": []},
                ensure_ascii=False,
            )
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if self.log_path:
            with self.log_path.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"user": user, "returned": json.loads(content)}, ensure_ascii=False) + "\n")

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8798)
    parser.add_argument("--log", default="")
    args = parser.parse_args()
    Handler.log_path = Path(args.log) if args.log else None
    if Handler.log_path:
        Handler.log_path.parent.mkdir(parents=True, exist_ok=True)
        Handler.log_path.write_text("", encoding="utf-8")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
