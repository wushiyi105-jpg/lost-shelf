# Lost Shelf

**失物柜。公开货架只展示可公开的类别、颜色、地点和柜号；私有特征只在柜台核验，交割单独留一张可回访的单。**

Lost Shelf 处理的是失物柜最具体的一刻：两件长得一样，只有失主知道那一处；工作人员不能凭公开描述把东西交出去，也不能把私有核验线索贴到公开货架上。

## 这次交付的真实样例

内置一份 12 个柜格、8 件拾物、6 份失物报告的真实柜面：

- `F-001` 和 `F-002` 都是 A 区前台的黑色折叠伞，公开描述完全相同；`F-001` 私有特征是“伞柄无贴纸”，`F-002` 是“伞柄有橙色小猫贴纸”。
- `L-001` 林岚报告 11 月 28 日 17:00–18:00 在一楼前台丢了黑色雨伞，私有特征是“伞柄有橙色小猫贴纸”。`M-001` 对 `F-001` 核验不符，已排除；`M-002` 对 `F-002` 核验一致，`F-002` 为 `L-001` 预占，报告进入 `ready`。
- `F-006` 红色围巾已由 `L-003` 交割，单据 `LS-2026-001`；该物品和旧候选不能重复认领。
- 当前计数：**7 件在柜（6 在柜 + 1 待交割）、4 份待核报告、1 份可交割、1 份已关闭、5 个待核候选、1 笔历史交割**。

这些数字来自当前 SQLite 数据库，不是截图倒推；页面、CLI `summary` 和 `examples/check.json` 使用同一份数据。

## 跑起来

```powershell
uv sync --locked
uv run python -m lost_shelf seed
uv run python -m lost_shelf web --port 8000
```

打开 `http://127.0.0.1:8000`。

- 数据库默认 `data/lost-shelf.db`，环境变量 `LOST_SHELF_DB` 可覆盖。
- 照片默认 `data/photos`，环境变量 `LOST_SHELF_PHOTOS` 可覆盖。
- 设置默认 `data/settings.json`，模型 Key 用 Fernet 密钥单独加密。
- 旧库只有 `records` 表时，`init_db()` 会先 `stamp 0001` 再升级到 `0002`，旧记录保留；不会直接覆盖旧库。

其他命令：

```powershell
uv run python -m lost_shelf summary
uv run python -m lost_shelf doctor
uv run python -m lost_shelf export --out-dir examples
uv run python -m lost_shelf demo
uv run python -m lost_shelf seed --reset
```

`seed --reset` 会清空当前业务表并重建，只用于本地演示；不要对真实数据执行。

## 一条完整路径

1. **柜面** `/app`：按 12 个柜格看物品；空柜保留编号，可直接登记。右侧按失物报告看候选。
2. **登记拾物** `/app/items/new`：柜格、公开描述、私有特征、拾到时间地点、可选照片。私有特征只出现在工作人员页面。
3. **失物报告** `/app/reports/new`：公开字段 + 私有特征；保存后按类别、颜色生成公开候选，地点和时间窗作为排序证据。
4. **公开候选与私有核验** `/app/reports/{id}/matches`：左边报告，右边候选；工作人员对照双方私有特征，结论只能是“一致，预占”或“不符，排除”。核验一致后报告进入 `ready`。
5. **交割** `/app/candidates/{id}/handover`：只有核验一致、物品未被其他报告预占、报告未关闭才能提交；生成 `LS-2026-xxx` 交割单，物品变 `returned`，报告关闭，其余候选关闭。
6. **回访与导出** `/app/claims`、`/app/exports`：按交割单回看领取人、经办人、核验备注、时间；导出 CSV、Markdown 交割单、`check.json`、`SHA256SUMS.txt` 和确定性 ZIP。

## 真实产物

`examples/` 是当前数据库导出的，不是手写样例：

```text
examples/
  unclaimed.csv            7 件在柜物品，仅公开字段
  matches.csv              6 份报告共 8 个候选，含工作人员核验结果
  handovers.csv            1 笔历史交割
  receipts/CL-2026-001.md  LS-2026-001 交割单
  check.json               计数与源文件 SHA-256
  SHA256SUMS.txt
  lost-shelf-pack.zip      上述文件的确定性归档
```

`unclaimed.csv` 不包含 `private_feature`、报告人联系方式、核验备注；`matches.csv` 是工作人员导出，只保留核验结论和经办人，不包含私有特征原文或自由文本备注（备注只在柜台页面显示）。`check.json` 只保留计数与哈希，不包含模型 Key、照片原文件或私有特征。

## 公开与私有边界

- `/shelf` 只从 `item_public_view()` 取字段：物品编号、柜格、区域、类别、颜色、公开描述、拾到时间地点、状态。
- `/app`、`/app/items/{id}`、`/app/reports/{id}/matches` 是柜台页面，会显示私有特征；本地单机版没有多用户登录，部署到多人环境前必须加身份与权限层。
- AI 助手只允许提取 `category`、`color`、`place`、`window_start`、`window_end`、`public_note`。发送前先在本机生成公开文本预览，用户勾选确认后才请求模型；私有特征、联系方式、证件号和银行卡号不进入请求。模型返回的字段全部标“待确认”，保存仍走失物报告表单校验。
- 未配置 Key、鉴权失败、限流、超时或 JSON 不合法时，页面保留原文并说明失败原因，不会用本地规则假装 AI 成功。

## AI 设置

`/app/settings/ai` 支持 OpenAI 兼容的 `/chat/completions`：

- 保存 Base URL、模型名、Key；保存动作不请求模型。
- Key 以 Fernet 密文本机保存，页面只显示末四位；`delete-key` 可删除。
- AI 助手先展示「将发送给模型的公开文本」，勾选确认后才发请求；私有特征和联系方式只留在本机。
- “测试连接”才发一次最小请求，结果写入 `last_test_ok` / `last_test_error`。
- CI 不调用第三方模型；真实模型连接需要你用自己的 Key 验证。

## 工程

FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer，Python ≥3.10。分层：

```text
lost_shelf/domain/     公开匹配、私有核验、交割前置条件、交割单文本
lost_shelf/app/        工作台、详情、导出、AI 草稿
lost_shelf/ports/      ModelClient / Store 协议
lost_shelf/adapters/   SQLAlchemy 模型、OpenAI 兼容客户端
lost_shelf/iface/      FastAPI 路由、产品配置、设置加密
```

本地检查：

```powershell
uv run ruff check .
uv run mypy lost_shelf
uv run pytest --cov=lost_shelf --cov-report=term-missing
uv run alembic upgrade head
```

CI 在 Python 3.10 / 3.12 上跑锁依赖、Ruff、Mypy、pytest + coverage（≥70%）、空库迁移、真实导出、Docker health；tag 时构建 GHCR 镜像并发布 Release 资产。

## 已知边界

- 本地单机版，无多用户登录、角色权限和审计签名；多人部署前必须补身份层。
- 照片只接受 JPEG/PNG/WebP、≤3 MB；不做 EXIF 清洗、病毒扫描或 OCR。
- 公开货架是独立页面，但同一进程的柜台页面没有鉴权；这不是公网多租户实现。
- 真实用户试用、真实模型连接、弱网、手机键盘展开仍需实测。
- 交割单是本地记录，不是法律意义上的电子签名或第三方存证。

## 界面证据

以下为本机实跑、Playwright + Chromium 无头截图的真实页面，不是效果图：

![柜面 1280](assets/shots/02-workbench-1280.png)

![公开货架 1280](assets/shots/03-shelf-1280.png)

![私有核验 1280](assets/shots/06-match-1280.png)

![交割单 1280](assets/shots/08-receipt-1280.png)

- 页面已按 1280 / 768 / 390 / 360 实际渲染并检查横向溢出；完整核验与交割流程由 HTTP 测试覆盖。
- 404 和真实 409 冲突页都有截图；409 由两个页面先后保存同一物品触发，第二个页面确实是旧版本。
- 全部截图、指标和录屏见 `assets/shots/`、`assets/shots-metrics.json`、`assets/demo.gif`。
- 截图脚本使用 Playwright 驱动 Chromium；证据只证明本机当前构建的页面状态，不替代真实用户试用。

## 作者

小米 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 17612850106

## 许可

MIT。
