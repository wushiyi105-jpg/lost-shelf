"""产品配置：文案、字段、样例和主题只在这里改。"""

PRODUCT = {
  "name": "Lost Shelf",
  "scope": "local",
  "slug": "lost-shelf",
  "pkg": "lost_shelf",
  "cn": "失物柜",
  "kicker": "失物候选与私有核验",
  "headline": "两件长得一样，只有失主知道那一处。",
  "deck": "公开列表只显示安全字段；失主补非公开特征后再匹配，交割必须由工作人员登记。",
  "action": "核对认领候选",
  "steps": [
    "登记拾物",
    "按公开特征找候选",
    "核验私有特征并交割"
  ],
  "fields": [
    {
      "name": "found",
      "label": "拾物（id,item,color,place,time,feature,status）",
      "rows": 10
    },
    {
      "name": "claims",
      "label": "认领（claim,item,color,place,window,secret）",
      "rows": 5
    }
  ],
  "sample": {
    "found": "id,item,color,place,time,feature,status\nF1,雨伞,黑,前台,2026-11-20,伞柄有贴纸,待认领\nF2,雨伞,黑,前台,2026-11-20,伞柄无贴纸,待认领\nF3,水杯,白,二楼,2026-11-21,杯底刻字,待认领\nF4,耳机,灰,会议室,2026-11-21,无,待认领\nF5,钥匙,银,门口,2026-11-22,三把一串,待认领\nF6,围巾,红,阅览室,2026-11-22,无,已归还\nF7,充电器,黑,二楼,2026-11-23,无,待认领\nF8,笔记本,蓝,前台,2026-11-23,内页名字,待认领",
    "claims": "claim,item,color,place,window,secret\nC1,雨伞,黑,前台,2026-11-20,伞柄有贴纸\nC2,雨伞,黑,前台,2026-11-20,伞柄无贴纸\nC3,笔记本,蓝,前台,2026-11-23,内页名字"
  },
  "theme": {
    "bg": "#e9e6dd",
    "surface": "#fbf9f1",
    "ink": "#2c2b25",
    "muted": "#716d62",
    "line": "#d7d0c1",
    "accent": "#7a5a2e",
    "accent2": "#3f635e",
    "radius": "6px",
    "font": "system-ui, sans-serif",
    "serif": "Georgia, serif"
  },
  "layout": "board"
}
