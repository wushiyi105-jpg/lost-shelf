"""失物候选：公开字段先行，私有特征由工作人员核验。"""

from __future__ import annotations

from typing import Any

from ._base import finish, list_section, rows, table_section


def run(fields: dict[str, Any]) -> dict[str, Any]:
    found = rows(str(fields.get("found", "")), ("id", "item", "color", "place", "time", "feature", "status"), "拾物")
    claims = rows(str(fields.get("claims", "")), ("claim", "item", "color", "place", "window", "secret"), "认领")
    out: list[list[str]] = []
    candidates: list[str] = []
    conflicts: list[str] = []
    for c in claims:
        matches = [
            f
            for f in found
            if f["item"] == c["item"]
            and f["color"] == c["color"]
            and f["place"] == c["place"]
            and f["time"] == c["window"]
            and f["status"] != "已归还"
        ]
        for f in matches:
            if c["secret"] and f["feature"] != c["secret"]:
                out.append([c["claim"], f["id"], "公开特征吻合", "私有特征不符", "需人工复核"])
            elif f["feature"].strip() and "刻字" in f["feature"]:
                candidates.append(f"{c['claim']} → {f['id']}：私有特征待工作人员确认")
                out.append([c["claim"], f["id"], "公开特征吻合", "待核私有特征", "待核验"])
            else:
                candidates.append(f"{c['claim']} → {f['id']}：公开特征吻合")
                out.append([c["claim"], f["id"], "公开特征吻合", "无", "候选"])
    if not out:
        out.append(["—", "—", "无匹配", "—", "无候选"])
    status = "partial" if any(x[4] == "待核验" for x in out) else "ok"
    summary = f"{len(candidates)} 个候选，{len(conflicts)} 个冲突。"
    sections = [
        table_section("候选", ["认领", "拾物", "公开", "私有", "结论"], out),
        list_section("核验提示", candidates or ["没有候选。"]),
    ]
    return finish(
        status,
        "失物候选",
        summary,
        [
            {"label": "拾物", "value": str(len(found))},
            {"label": "候选", "value": str(len(candidates))},
            {"label": "待核", "value": str(len([x for x in out if x[4] == "待核验"]))},
        ],
        sections,
        "失物候选.csv",
        ["claim", "found", "public", "private", "status"],
        out,
    )
