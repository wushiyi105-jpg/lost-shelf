"""AI 失物匹配复核：判断、解释、处置备忘录，以及读取工具结果的有限规划。

模型只读应用层整理过的报告、公开候选、私有核验结论和交割状态。
私有特征原文、联系方式不进模型；是否一致、能否交割由领域规则判定，
工具不接受任意候选编号、文件路径、SQL 或网络地址。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from lost_shelf.ports.model_client import ModelClient, ModelError

MAX_STEPS = 5
MAX_TEXT = 6000
LIMITS = (
    "只核对本次报告与候选的公开类别/颜色/地点/时间窗、私有核验结论与交割状态；"
    "不读取私有特征原文和联系方式，不核验物品归属真伪，也不补登未录入的口头特征。"
)
ALLOWED_TOOLS = {
    "report_context": "读取报告类别、颜色、地点、时间窗、状态和候选统计；无参数。",
    "pending_candidates": "读取尚未完成私有核验或待处理的候选；无参数。",
    "candidate_context": "读取一个候选的公开描述、共有项、私有核验结论与状态；参数只能是本次清单内的候选编号。",
    "handover_basis": "按领域规则汇总交割前置条件、阻断原因和可进入交割的条件；无参数。",
}


class ReviewError(ValueError):
    """用户可读的复核失败；页面保留原报告并给重试/手工处理入口。"""


class Citation(BaseModel):
    source: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=160)
    value: str = Field(default="", max_length=240)


class Judgment(BaseModel):
    severity: Literal["none", "low", "medium", "high"]
    categories: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=2000)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    points: list[str] = Field(default_factory=list, max_length=8)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=600)


class Memo(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=MAX_TEXT)
    citations: list[Citation] = Field(default_factory=list, max_length=12)


class PlanDecision(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=600)


def _text(value: Any, limit: int = 240) -> str:
    return str(value if value is not None else "")[:limit]


def _public_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    item = candidate.get("item") or {}
    shared = (candidate.get("public_summary") or {}).get("shared", [])
    return {
        "candidate_id": _text(candidate.get("id"), 24),
        "item_id": _text(item.get("id"), 24),
        "slot_id": _text(item.get("slot_id"), 24),
        "zone": _text(item.get("zone"), 40),
        "category": _text(item.get("category"), 24),
        "color": _text(item.get("color"), 24),
        "public_note": _text(item.get("public_note"), 160),
        "found_at": _text(item.get("found_at"), 24),
        "found_place": _text(item.get("found_place"), 60),
        "item_status": _text(item.get("status"), 20),
        "shared": [str(item) for item in shared],
        "private_result": _text(candidate.get("private_result"), 20),
        "status": _text(candidate.get("status"), 20),
        "note": _text(candidate.get("note"), 300),
        "verified_by": _text(candidate.get("verified_by"), 40),
    }


def build_context(detail: dict[str, Any]) -> dict[str, Any]:
    """只发送复核所需的公开业务字段；私有特征、联系方式、照片路径不进模型。"""
    report = detail.get("report") or {}
    raw_candidates = detail.get("candidates") or []
    candidates = [_public_candidate(row) for row in raw_candidates]
    pending = [c for c in candidates if c["status"] == "open" or c["private_result"] == "pending"]
    mismatch = [c for c in candidates if c["private_result"] == "mismatch"]
    verified = [c for c in candidates if c["status"] == "verified"]
    counts = {
        "total": len(candidates),
        "verified": len(verified),
        "pending": len(pending),
        "mismatch": len(mismatch),
    }
    counts["problems"] = counts["pending"] + counts["mismatch"]
    metrics = [
        {"label": "候选总数", "value": str(counts["total"])},
        {"label": "已核验", "value": str(counts["verified"])},
        {"label": "待核验", "value": str(counts["pending"])},
        {"label": "特征不符", "value": str(counts["mismatch"])},
    ]
    return {
        "report_id": _text(report.get("id"), 40),
        "report": {
            "id": _text(report.get("id"), 24),
            "reporter_name": _text(report.get("reporter_name"), 80),
            "category": _text(report.get("category"), 24),
            "color": _text(report.get("color"), 24),
            "place": _text(report.get("place"), 60),
            "window_start": _text(report.get("window_start"), 24),
            "window_end": _text(report.get("window_end"), 24),
            "status": _text(report.get("status"), 20),
        },
        "candidates": candidates,
        "pending": pending,
        "mismatch": mismatch,
        "metrics": metrics,
        "counts": counts,
        "allowed_tools": ALLOWED_TOOLS,
        "limits": LIMITS,
    }


def _tool_report_context(context: dict[str, Any]) -> dict[str, Any]:
    report = context["report"]
    counts = context["counts"]
    return {
        "report": report,
        "counts": counts,
        "metrics": context["metrics"],
        "quick_summary": (
            f"报告 {report['id']}（{report['category']} · {report['color']} · {report['place']}）"
            f"状态 {report['status']}；{counts['total']} 个候选，{counts['verified']} 已核验，"
            f"{counts['pending']} 待核验，{counts['mismatch']} 特征不符。"
        ),
    }


def _tool_pending_candidates(context: dict[str, Any]) -> dict[str, Any]:
    pending = context["pending"]
    return {
        "pending": pending,
        "count": len(pending),
        "summary": f"{len(pending)} 个候选尚未完成私有核验或待处理。" if pending else "没有待处理候选。",
    }


def _tool_candidate_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"candidate_id"}:
        raise ReviewError("candidate_context 只接受 candidate_id 参数")
    candidate_id = _text(args.get("candidate_id"), 60).strip()
    if not candidate_id:
        raise ReviewError("candidate_context 需要本次清单中的候选编号")
    item = next((row for row in context["candidates"] if row["candidate_id"] == candidate_id), None)
    if item is None:
        raise ReviewError("该候选不在本次报告中，不能读取任意物品")
    return {
        **item,
        "summary": (
            f"{item['category']} · {item['color']} · {item['public_note']}；"
            f"共有项：{', '.join(item['shared']) or '无'}；"
            f"私有核验：{item['private_result']}，状态：{item['status']}。"
        ),
    }


def _tool_handover_basis(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    actions: list[str] = []
    if counts["mismatch"]:
        actions.append("私有特征不符的候选必须排除，不能进入交割。")
    if counts["pending"]:
        actions.append("待核验候选先由工作人员核对私有特征，一致并核验后才可交割。")
    if counts["problems"] == 0:
        actions.append("至少一项候选已核验一致；仍需按交割前置条件复核物品状态与报告状态。")
    return {
        "can_handover": counts["mismatch"] == 0 and counts["pending"] == 0 and counts["verified"] > 0,
        "verified_count": counts["verified"],
        "pending_count": counts["pending"],
        "mismatch_count": counts["mismatch"],
        "actions": actions,
        "limits": LIMITS,
        "summary": (
            f"还有 {counts['pending']} 个待核验、{counts['mismatch']} 个特征不符；不能直接交割。"
            if counts["problems"]
            else "候选已完成私有核验；可进入交割前置条件复核。"
        ),
        "note": "是否一致、能否交割由领域规则按候选状态和物品状态计算；模型只解释和起草建议。",
    }


def execute_tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise ReviewError(f"未登记的工具：{name}")
    if not isinstance(args, dict):
        raise ReviewError("工具参数必须是对象")
    if name != "candidate_context" and args:
        raise ReviewError(f"{name} 不接受参数")
    if name == "report_context":
        return _tool_report_context(context)
    if name == "pending_candidates":
        return _tool_pending_candidates(context)
    if name == "candidate_context":
        return _tool_candidate_context(context, args)
    if name == "handover_basis":
        return _tool_handover_basis(context)
    raise ReviewError(f"未登记的工具：{name}")


def _resolve_source(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    source: str,
) -> tuple[str, str] | None:
    source = source.strip()
    if source == "summary":
        return "报告摘要", context["report"]["category"]
    if source.startswith("metric:"):
        label = source.split(":", 1)[1]
        metric = next((item for item in context["metrics"] if item["label"] == label), None)
        if metric is None:
            return None
        return f"指标 · {label}", metric["value"]
    if source.startswith("candidate:"):
        rest = source.split(":", 1)[1]
        if "." not in rest:
            return None
        candidate_id, field = rest.split(".", 1)
        item = next((row for row in context["candidates"] if row["candidate_id"] == candidate_id), None)
        if item is None or field not in item:
            return None
        return f"候选 {item['item_id']} · {field}", str(item[field])
    if source.startswith("tool:"):
        try:
            step_no = int(source.split(":", 1)[1])
        except ValueError:
            return None
        step = next((item for item in history if int(item.get("step", 0)) == step_no), None)
        if step is None or step.get("error"):
            return None
        return f"工具 {step['tool']} 第 {step_no} 步", str(step.get("summary") or "")[:200]
    return None


def _normalize_citations(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    raw: list[Citation],
) -> tuple[list[dict[str, str]], list[str]]:
    citations: list[dict[str, str]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for citation in raw:
        source = citation.source.strip()
        if not source or source in seen:
            continue
        resolved = _resolve_source(context, history, source)
        if resolved is None:
            dropped.append(source)
            continue
        label, value = resolved
        citations.append({"source": source, "label": label, "value": value})
        seen.add(source)
    return citations, dropped


SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _floor_severity(counts: dict[str, Any]) -> str:
    if counts["mismatch"]:
        return "high"
    if counts["pending"]:
        return "medium"
    return "none"


def _parse_judgment(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        judgment = Judgment.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型判断字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, judgment.citations)
    counts = context["counts"]
    floor = _floor_severity(counts)
    severity: str = judgment.severity
    if counts["problems"] and SEVERITY_RANK[severity] < SEVERITY_RANK[floor]:
        severity = floor
    uncertainties = [str(item)[:400] for item in judgment.uncertainties] + [f"来源未定位：{item}" for item in dropped]
    if counts["problems"]:
        note = f"本次有 {counts['pending']} 个待核验、{counts['mismatch']} 个特征不符，未通过交割前权利检查"
        if not any("待核验" in item or "不符" in item for item in uncertainties):
            uncertainties.append(note)
    if not any("私有特征" in item or "联系方式" in item or "归属" in item for item in uncertainties):
        uncertainties.append(LIMITS)
    return {
        "severity": severity,
        "categories": [str(item)[:60] for item in judgment.categories],
        "rationale": judgment.rationale,
        "citations": citations,
        "uncertainties": uncertainties,
    }


def _parse_explanation(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        explanation = Explanation.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型解释字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, explanation.citations)
    counts = context["counts"]
    fact = (
        f"领域层结果：{counts['total']} 个候选，{counts['verified']} 已核验，"
        f"{counts['pending']} 待核验，{counts['mismatch']} 特征不符。"
    )
    points = [fact] + [str(item)[:500] for item in explanation.points]
    uncertainty = explanation.uncertainty
    if dropped:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"来源未定位：{', '.join(dropped)}"
    if not uncertainty:
        uncertainty = LIMITS
    return {
        "summary": explanation.summary,
        "points": points,
        "citations": citations,
        "uncertainty": uncertainty,
    }


def _parse_memo(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        memo = Memo.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型生成字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, memo.citations)
    body = memo.body.strip()
    if not body:
        raise ReviewError("模型没有生成可保存的匹配处置备忘录")
    counts = context["counts"]
    pending_notice = ""
    if counts["problems"]:
        pending_notice = (
            f"待核实：{counts['pending']} 个待核验、{counts['mismatch']} 个特征不符；未处理前不要按本次报告交割。"
        )
        if pending_notice not in body:
            body = (body[: MAX_TEXT - len(pending_notice) - 2].rstrip() + "\n\n" + pending_notice).strip()
    boundary = f"核验边界：{LIMITS}"
    if boundary not in body:
        body = (body[: MAX_TEXT - len(boundary) - 2].rstrip() + "\n\n" + boundary).strip()
    return {
        "title": memo.title,
        "body": body,
        "citations": citations,
        "dropped_sources": dropped,
        "pending_notice": pending_notice,
        "saved_at": "",
        "edited_at": "",
    }


def run_review(
    detail: dict[str, Any], client: ModelClient, model_label: str = "", tool_executor: Callable[..., Any] | None = None
) -> dict[str, Any]:
    tool_call = tool_executor or execute_tool

    context = build_context(detail)
    first = tool_call("report_context", {}, context)
    history: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "report_context",
            "args": {},
            "summary": first["quick_summary"],
            "result": first,
        }
    ]
    stop_reason = "step_limit"
    for step_no in range(2, MAX_STEPS + 1):
        try:
            raw = client.plan_trace(context, history)
            decision = PlanDecision.model_validate(raw)
        except ModelError:
            raise
        except ValidationError:
            stop_reason = "invalid_action"
            break
        if decision.action == "finish":
            stop_reason = "finished"
            history.append(
                {
                    "step": step_no,
                    "tool": "finish",
                    "args": {},
                    "summary": decision.reason or "模型判断资料已足够，结束规划",
                    "result": {},
                }
            )
            break
        key = (decision.action, json.dumps(decision.args, ensure_ascii=False, sort_keys=True))
        if any(
            item["tool"] == decision.action
            and json.dumps(item.get("args", {}), ensure_ascii=False, sort_keys=True) == key[1]
            for item in history
        ):
            stop_reason = "duplicate_action"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": "重复调用同一工具和参数，已停止",
                    "summary": "重复动作，已停止",
                }
            )
            break
        try:
            tool_result = tool_call(decision.action, decision.args, context)
        except ReviewError as exc:
            stop_reason = "tool_error"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": str(exc),
                    "summary": f"工具失败：{exc}",
                }
            )
            continue
        history.append(
            {
                "step": step_no,
                "tool": decision.action,
                "args": decision.args,
                "summary": str(tool_result.get("summary") or "工具返回结果"),
                "result": tool_result,
            }
        )
        stop_reason = "max_steps"
    if stop_reason == "step_limit":
        stop_reason = "max_steps"

    judgment = _parse_judgment(client.judge_trace(context, history), context, history)
    explanation = _parse_explanation(client.explain_trace(context, history, judgment), context, history)
    memo = _parse_memo(client.generate_memo(context, history, judgment, explanation), context, history)
    severity_label = {
        "none": "无风险",
        "low": "低风险",
        "medium": "中风险",
        "high": "高风险",
    }.get(judgment["severity"], judgment["severity"])
    counts = context["counts"]
    return {
        "mode": "lost-review",
        "source_report_id": context["report_id"],
        "report": context["report"],
        "title": f"失物匹配复核 · {context['report']['id']}",
        "status": context["report"]["status"],
        "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_label": model_label,
        "sent_scope": {
            "fields": "报告类别/颜色/地点/时间窗/状态、候选公开描述/共有项/私有核验结论/状态与工具返回",
            "excluded": "私有特征原文、联系方式、照片路径、模型 Key、设置和原始表单",
        },
        "judgment": judgment,
        "explanation": explanation,
        "memo": memo,
        "tool_trace": history,
        "stop_reason": stop_reason,
        "severity_label": severity_label,
        "counts": counts,
        "summary": f"{severity_label} · {judgment['rationale'][:80]}",
    }


def review_markdown(review: dict[str, Any]) -> str:
    result = review.get("result") or {}
    memo = result.get("memo") or {}
    judgment = result.get("judgment") or {}
    explanation = result.get("explanation") or {}
    lines = [
        f"# {memo.get('title', '匹配处置备忘录')}",
        "",
        f"- 失物报告：{result.get('source_report_id', '')}",
        f"- 判断：{result.get('severity_label', '')}",
        f"- 报告状态：{result.get('status', '')}",
        "",
        "## 判断",
        "",
        str(judgment.get("rationale", "")),
        "",
    ]
    for item in judgment.get("uncertainties", []):
        lines.append(f"- 待核实：{item}")
    lines += ["", "### 判断引用", ""]
    for item in judgment.get("citations", []):
        lines.append(f"- `{item['source']}` · {item['label']}：{item['value']}")
    lines += ["", "## 解释", "", str(explanation.get("summary", "")), ""]
    for item in explanation.get("points", []):
        lines.append(f"- {item}")
    if explanation.get("uncertainty"):
        lines += ["", f"待核实：{explanation['uncertainty']}"]
    lines += ["", "## 工具轨迹", "", "| 步 | 工具 | 返回摘要 | 错误 |", "| --- | --- | --- | --- |"]
    for step in result.get("tool_trace", []):
        lines.append(
            f"| {step.get('step', '')} | `{step.get('tool', '')}` | "
            f"{str(step.get('summary', '')).replace('|', '/')} | {str(step.get('error', '') or '').replace('|', '/')} |"
        )
    lines += ["", "## 匹配处置备忘录", "", str(memo.get("body", "")), ""]
    if memo.get("edited_at"):
        lines.append(f"最后编辑：{memo['edited_at']}")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ALLOWED_TOOLS",
    "Citation",
    "Explanation",
    "Judgment",
    "Memo",
    "PlanDecision",
    "ReviewError",
    "build_context",
    "execute_tool",
    "review_markdown",
    "run_review",
]
