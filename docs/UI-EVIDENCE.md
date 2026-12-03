# UI 证据

本仓 20 张真实浏览器截图，均由 Playwright 驱动 Chromium，按 CSS 视口尺寸截取当前 v0.1.3 构建；指标见 `assets/shots-metrics.json`。

| 文件 | 视口 | 页面 | 状态 |
| --- | --- | --- | --- |
| `assets/shots/01-landing-1280.png` | 1280×900 | 落地页 | 200 |
| `assets/shots/02-workbench-1280.png` | 1280×900 | 柜面 | 200 |
| `assets/shots/03-shelf-1280.png` | 1280×900 | 公开货架 | 200 |
| `assets/shots/04-item-1280.png` | 1280×900 | 物品详情（含私有线索） | 200 |
| `assets/shots/05-report-1280.png` | 1280×900 | 失物报告详情 | 200 |
| `assets/shots/06-match-1280.png` | 1280×900 | 匹配与私有核验 | 200 |
| `assets/shots/07-handover-1280.png` | 1280×900 | 交割填写 | 200 |
| `assets/shots/08-receipt-1280.png` | 1280×900 | 交割单 | 200 |
| `assets/shots/09-exports-1280.png` | 1280×900 | 导出目录 | 200 |
| `assets/shots/10-assistant-1280.png` | 1280×900 | AI 助手（未配置） | 200 |
| `assets/shots/11-settings-1280.png` | 1280×900 | 模型设置 | 200 |
| `assets/shots/12-workbench-768.png` | 768×900 | 柜面平板 | 200 |
| `assets/shots/13-workbench-390.png` | 390×900 | 柜面手机 | 200 |
| `assets/shots/14-match-390.png` | 390×900 | 匹配手机 | 200 |
| `assets/shots/15-not-found-390.png` | 390×900 | 404 | 404 |
| `assets/shots/16-workbench-360.png` | 360×900 | 柜面窄屏 | 200 |
| `assets/shots/17-conflict-409-1280.png` | 1280×900 | 真实 409 冲突 | 409 |
| `assets/shots/18-settings-390.png` | 390×900 | 设置保存成功（手机） | 200 |
| `assets/shots/19-settings-refreshed-390.png` | 390×900 | 设置刷新后保留（手机） | 200 |
| `assets/shots/20-assistant-preview-1280.png` | 1280×900 | AI 公开文本预览与隐去项 | 200 |

## 已核对的交互

- 1280 / 768 / 390 / 360 截图的 `scrollWidth` 均等于 `innerWidth`，页面无横向溢出；表格在自身容器内横滑。
- 公开货架不出现“橙色小猫贴纸”“138****0201”；匹配页和物品详情会显示私有特征，边界符合本地单机柜台设定。
- 柜面空柜保留编号，`/app/items/new?slot=A-01` 会预选柜格。
- 真实 409 由两个浏览器上下文先后打开 `F-001` 编辑页触发：第一个页面保存后版本从 r1 变 r2，第二个页面用旧 `base_revision=1` 提交，返回 409 且不覆盖；截图中的“当前版本为 2”来自数据库。
- 交割单页面的字段标签来自 `receipt_lines()`，不是把整行塞进“记录”列。
- 导出页的“物品”计数直接读取 `check["counts"]["items"]`，不显示 Python 方法对象。
- 设置页保存 POST 返回 303 到 `/app/settings?saved=1`，手机截图显示“设置已保存。”；去掉查询参数刷新后提示消失，`前台值班` / `件` 仍在。
- AI 助手先显示“将发送给模型的公开文本”；截图中的手机号、邮箱和显式私有特征段已在本机替换，未发送列表同时列出私有特征和联系方式。

## 录屏

`assets/demo.gif` 为 560×350 的 Playwright 主流程录屏：公开货架 → 柜面 → 报告匹配 → 私有核验 → 交割单。录屏源文件不入库，只提交压缩后的 GIF。

## 未覆盖

- 真实用户试用、真实模型连接、弱网、手机键盘展开仍需实测。
- 截图只证明本机当前构建的页面状态；不替代多人部署的权限测试。
- 旧版 `/legacy` 页面未纳入本轮截图，兼容性由 HTTP 测试覆盖。

## 真实路由截图（D5）

- 截图不是离线模板渲染：同提交启动 uvicorn，SQLite 中创建真实暂停任务，Playwright 访问 `/app/review-tasks/{task_id}`。
- 宽度：1280 / 768 / 390 / 360；证据 JSON 同时记录取消 POST、恢复 POST 与完成态页面检查。
