"""产品配置：文案、公开字段、AI 允许写入的字段和主题。"""

from typing import Any

PRODUCT: dict[str, Any] = {
    "name": "Lost Shelf",
    "version": "0.1.10",
    "scope": "local",
    "slug": "lost-shelf",
    "kind": "lost-shelf",
    "pkg": "lost_shelf",
    "cn": "失物柜",
    "kicker": "失物柜 · 公开货架与私有核验",
    "headline": "两件长得一样，只有失主知道那一处。",
    "deck": "登记拾物和柜格，先按公开特征筛候选；私有特征只在柜台核验，交割单独留一张可复核的单。",
    "action": "打开今日柜面",
    "steps": ["登记拾物与柜格", "按公开特征找候选", "核验私有特征", "登记交割与回访"],
    "fields": [
        {"name": "category", "label": "物品类别", "placeholder": "雨伞 / 保温杯 / 耳机"},
        {"name": "color", "label": "颜色", "placeholder": "黑色 / 白色 / 灰色"},
        {"name": "place", "label": "可能丢失地点", "placeholder": "一楼前台 / 二楼阅览区"},
        {"name": "window_start", "label": "时间窗开始", "placeholder": "2026-11-28T17:00:00+08:00"},
        {"name": "window_end", "label": "时间窗结束", "placeholder": "2026-11-28T18:00:00+08:00"},
        {"name": "public_note", "label": "公开描述（不能写私有特征）", "placeholder": "黑色折叠伞，短柄"},
    ],
    "legacy_sample": {
        "found": "id,item,color,place,time,feature,status\nF1,雨伞,黑,前台,2026-11-20,伞柄有贴纸,待认领\nF2,雨伞,黑,前台,2026-11-20,伞柄无贴纸,待认领\nF3,水杯,白,二楼,2026-11-21,杯底刻字,待认领\nF4,耳机,灰,会议室,2026-11-21,无,待认领\nF5,钥匙,银,门口,2026-11-22,三把一串,待认领\nF6,围巾,红,阅览室,2026-11-22,无,已归还\nF7,充电器,黑,二楼,2026-11-23,无,待认领\nF8,笔记本,蓝,前台,2026-11-23,内页名字,待认领",
        "claims": "claim,item,color,place,window,secret\nC1,雨伞,黑,前台,2026-11-20,伞柄有贴纸\nC2,雨伞,黑,前台,2026-11-20,伞柄无贴纸\nC3,笔记本,蓝,前台,2026-11-23,内页名字",
    },
    "sample": {
        "items": 8,
        "reports": 6,
        "active": 7,
        "returned": 1,
        "ready": 1,
    },
    "ai_task": "从失物描述中提取类别、颜色、地点和时间窗；不读取也不生成私有特征。",
    "ai_fields": ["category", "color", "place", "window_start", "window_end", "public_note"],
    "theme": {
        "bg": "#eee9dc",
        "surface": "#fbf8ef",
        "ink": "#28251f",
        "muted": "#726b5e",
        "line": "#d8cebd",
        "accent": "#a34e2d",
        "accent2": "#3b675d",
        "radius": "4px",
        "font": "system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif",
        "serif": "Georgia, 'Songti SC', serif",
    },
    "layout": "lockers",
}
