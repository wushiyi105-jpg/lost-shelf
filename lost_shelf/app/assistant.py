"""AI 字段草稿：模型只提出候选，保存仍走原校验与正式提交。"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from lost_shelf.ports.model_client import ModelClient, ModelError

PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
ID_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
BANK_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
PRIVATE_LINE_RE = re.compile(r"(?im)^[ \t]*(?:私有特征|私有标记|核验特征|仅内部)[ \t]*[:：][^\n]*$")
PRIVATE_INLINE_RE = re.compile(r"(?:私有特征|私有标记|核验特征|仅内部)\s*[:：]\s*[^。\n；;]*[。；;]?")


class Extraction(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)
    missing: list[Any] = Field(default_factory=list)
    notes: list[Any] = Field(default_factory=list)


def _missing_text(item: Any) -> str:
    if isinstance(item, dict):
        field = str(item.get("field") or "").strip()
        reason = str(item.get("reason") or "模型未提供").strip()
        return f"{field}：{reason}" if field else reason
    return str(item)


def _redact(pattern: re.Pattern[str], text: str, replacement: str) -> tuple[str, int]:
    return pattern.subn(replacement, text)


def sanitize_public_text(text: str) -> tuple[str, dict[str, int]]:
    """把可公开文本与私有内容分开；返回清洗后的文本和各类隐去计数。

    这是模型请求前的最后一道本地边界：即使调用方误传整段原文，手机号、邮箱、
    证件号、银行卡号和显式私有特征段也会先被移除。
    """
    public_text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    redactions: dict[str, int] = {}
    public_text, count = PRIVATE_LINE_RE.subn("", public_text)
    if count:
        redactions["私有特征段"] = redactions.get("私有特征段", 0) + count
    public_text, count = PRIVATE_INLINE_RE.subn("", public_text)
    if count:
        redactions["私有特征段"] = redactions.get("私有特征段", 0) + count
    public_text, count = _redact(PHONE_RE, public_text, "[已隐去手机号]")
    if count:
        redactions["手机号"] = count
    public_text, count = _redact(EMAIL_RE, public_text, "[已隐去邮箱]")
    if count:
        redactions["邮箱"] = count
    public_text, count = _redact(ID_RE, public_text, "[已隐去证件号]")
    if count:
        redactions["证件号"] = count
    public_text, count = _redact(BANK_RE, public_text, "[已隐去银行卡号]")
    if count:
        redactions["银行卡号"] = count
    public_text = re.sub(r"\n{3,}", "\n\n", public_text).strip()
    return public_text, redactions


def prepare_public_text(text: str, private_feature: str = "", contact: str = "") -> dict[str, Any]:
    """生成预览：只保留可发给模型的公开文本，私有字段仅留在本页/本机。"""
    public_text, redactions = sanitize_public_text(text)
    withheld: list[str] = []
    if private_feature.strip():
        withheld.append("私有特征 1 段（仅本机，不发送）")
    if contact.strip():
        withheld.append("联系方式 1 项（仅本机，不发送）")
    for label, count in redactions.items():
        withheld.append(f"{label} {count} 处已从公开文本隐去")
    return {
        "public_text": public_text,
        "private_feature": private_feature.strip(),
        "contact": contact.strip(),
        "withheld": withheld,
        "redactions": redactions,
    }


def generate_draft(
    text: str, client: ModelClient, product_fields: list[dict[str, Any]], model_label: str = ""
) -> dict[str, Any]:
    public_text, _ = sanitize_public_text(text)
    if not public_text.strip():
        raise ModelError("empty_public", "公开描述为空；请填写可公开的类别、颜色、地点或时间")
    payload = client.propose_fields(public_text)
    extraction = Extraction.model_validate(payload)
    allowed = {str(field["name"]): field for field in product_fields}
    fields: dict[str, str] = {}
    proposals: list[dict[str, str]] = []
    missing: list[str] = []
    for name, spec in allowed.items():
        raw = extraction.fields.get(name)
        if raw is None or str(raw).strip() == "":
            missing.append(f"{spec.get('label', name)}：模型未提供，待确认")
            continue
        value = str(raw)[:2000]
        fields[name] = value
        proposals.append(
            {
                "field": name,
                "label": str(spec.get("label", name)),
                "value": value,
                "status": "待确认",
                "source": model_label or "模型输出",
            }
        )
    for item in extraction.missing:
        text_item = _missing_text(item)
        if text_item and text_item not in missing:
            missing.append(text_item)
    for note in extraction.notes:
        text_note = str(note).strip()
        if text_note and text_note not in missing:
            missing.append(f"说明：{text_note}")
    summary = f"识别 {len(fields)} 个字段；{len(proposals)} 个候选待核对，{len(missing)} 项缺失。"
    return {
        "fields": fields,
        "field_proposals": proposals,
        "missing": missing,
        "notes": [str(n) for n in extraction.notes],
        "summary": summary,
        "ready": bool(fields),
        "needs_review": True,
        "model_label": model_label,
        "sent_text": public_text,
    }


__all__ = ["generate_draft", "Extraction", "prepare_public_text", "sanitize_public_text"]
