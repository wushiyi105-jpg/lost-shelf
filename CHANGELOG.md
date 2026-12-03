## 0.1.6 · 2026-12-03

- R3 并发补证：两条独立 SQLite 连接以同一 revision 同时保存复核备忘录，只一条成功，另一条返回可恢复冲突；数据库保留成功内容。仅测试与证据变更，业务代码不变。
- 版本 0.1.6。

# 变更记录

## 0.1.7 · 2026-12-03

- 按 Codex C1–C10 复验整改：工具执行改为显式注入，避免并发任务串线；模型调用前在数据库抢占执行权并预留 attempt，失败调用也计入 8 次预算；恢复、取消、配置指纹和确认页过期校验补齐。
- 复核完成时先落结果再写完成态，任务 ID 派生固定结果 ID，重复恢复不会重复生成复核单；任务页恢复真实产品用语和返回路由，补 1280/768/390/360 截图。
- 版本 0.1.7。

## 0.1.5 · 2026-12-03

- 按 R2 增加可恢复的 AI 复核任务：每次模型/工具调用成功即写 `records`（kind=`lost-task`）检查点；进程退出或请求中断后从第一个未完成调用继续，已完成的工具步骤不重复执行。
- 任务支持暂停恢复、取消、幂等键（报告 id + 报告更新时间）、并发 `version` 条件写、8 次模型调用/15 分钟预算；报告变化停在 `stale`，目的地/模型/Key 指纹变化停在 `config_changed`。
- 按 R3 把 `update_review` 改为带 revision 条件的原子 UPDATE，并发保存只允许一个写入者成功，冲突方拿到最新 revision。
- 按 R5 新增「同一决策器因 observation 改变下一步」的行为测试；按 R7 规划轨迹严格限制在 5 步内。
- 按 R8 在确认页和任务页显示本次请求目的地主机与模型名。
- 版本 `0.1.4 → 0.1.5`。

## 0.1.4 · 2026-12-02

### AI 匹配复核台

- 新增 `app/ai_review.py`：以失物报告为复核目标，组装公开上下文、四个受限只读工具（`report_context`/`pending_candidates`/`candidate_context`/`handover_basis`）、引用白名单解析、判断/解释/备忘录校验与最多 5 步规划收口。
- 端口 `ModelClient` 增 `plan_trace/judge_trace/explain_trace/generate_memo`；适配器 `OpenAICompatibleClient` 复用既有 OpenAI 兼容通道，新增 `_read_prompt`/`_request_json` 与四个复核方法。
- 判断风险下限由领域计数强制：存在特征不符候选至少 high，存在待核验候选至少 medium，全部已核验才可 none/low；引用只接受 `summary`/`metric:<标签>`/`candidate:<候选>.<字段>`/`tool:<步号>`。
- 复核草稿复用旧 `records` 表（kind=`lost-review`）；备忘录保存走 `revision` 乐观锁，旧版本提交返回 409，保留本次编辑并回填当前 revision。
- 新增四条复核提示词、复核页模板、`tests/test_ai_review.py`、本地测试桩与证据采集脚本；报告详情页新增「AI 匹配复核」入口。
- 版本号 0.1.3 → 0.1.4；测试 26 → 30，覆盖率 75.00%（闸门 70%）。

## 0.1.3 · 2026-12-01

### 模型输入边界

- AI 助手改为两步：先在本机生成「将发送给模型的公开文本」预览，用户核对并勾选确认后才发起模型请求。
- 公开描述输入框与私有特征、联系方式输入框分离；私有特征和联系方式只留在本机，不进入模型请求，也不写入草稿。
- 发请求前本地清洗手机号、邮箱、证件号、银行卡号和显式私有特征段；页面列出实际隐去项。
- `generate_draft` 在调用 `propose_fields` 前再次清洗，防止其他调用方绕过页面直接发送原文。
- 新增模拟客户端测试，断言预览不调用模型、未确认不调用模型、确认后的请求不含测试手机号/邮箱/私有特征。

### 设置页与工程

- `/app/settings` 保存后 303 到 `?saved=1` 并显示「设置已保存。」；去掉查询参数刷新后，显示名和单位仍保留。
- 新增设置页保存/刷新回归测试；测试从 23 增至 26。
- CI 新增 `Mypy` step（`uv run mypy lost_shelf`），修掉 12 个既有类型错误，20 个源文件 0 问题。
- 新增 `assets/shots/18-settings-390.png`、`19-settings-refreshed-390.png`、`20-assistant-preview-1280.png`；截图总数 17 → 20。

## 0.1.2 · 2026-12-01

### 失物柜工作台

- 从旧版「两段 CSV 字段核对」重做为完整失物柜：12 个柜格、拾物登记、失物报告、公开候选、私有核验、预占、交割单和回访。
- 新增 `shelf_slots`、`found_items`、`loss_reports`、`match_candidates`、`claim_events`、`activity_log`、`assistant_drafts` 七张业务表；保留旧 `records` 表和 `/legacy`、`/app/run` 兼容入口。
- 公开货架 `/shelf` 只展示 `item_public_view()` 白名单字段；私有特征、报告人联系方式、核验人不进入公开页面。
- 私有核验一致后才允许交割；交割会预占/归还物品、关闭报告和其余候选，并生成 `LS-2026-xxx` 交割单。
- 真实种子：8 件拾物，其中 `F-001`/`F-002` 为同款黑伞，仅私有特征不同；`F-002` 已被 `L-001` 预占，`F-006` 已交割；6 份报告、8 个候选、1 笔交割。
- 新增 CSV、Markdown 交割单、`check.json`、`SHA256SUMS.txt` 和确定性 ZIP 导出；`examples/` 为当前数据库真实导出。候选 CSV 只导出核验结论和经办人，不导出自由文本备注，避免私有特征随 CSV 泄露。
- AI 助手只允许提取公开字段（`category`、`color`、`place`、`window_start`、`window_end`、`public_note`），草稿回填失物报告表单；私有特征不交给模型。
- 工作台支持 1280 / 768 / 390 / 360 布局，空柜保留编号，主操作 ≥44px，含真实 404 与 409 页面。

### 数据与迁移

- `0002_lost_shelf_workbench.py` 新建业务表和索引；旧库只有 `records` 时先 `stamp 0001` 再升级，旧记录保留。
- `reset_database()` 仅用于 `seed --reset`，不在 Web 请求里调用。
- SQLite 使用 `render_as_batch`；隐私字段只存在本地数据库，不写入公开导出。

### 工程与验证

- 测试覆盖领域规则、HTTP 主流程、AI 草稿、导出哈希/确定性 ZIP、旧库迁移和真实 409。
- CI 增加 Python 3.10/3.12 矩阵、Ruff、pytest + coverage（阈值 70%）、空库迁移、导出校验、Docker health、tag GHCR 和 Release 资产。
- UI 证据：`assets/shots/` 17 张真实截图、`assets/shots-metrics.json` 指标、`assets/demo.gif` 主流程录屏。

### 已知边界

- 本地单机版无登录/角色权限；多人部署前必须补身份与授权层。
- 照片只做类型和大小检查，不做 EXIF 清洗、病毒扫描或 OCR。
- 真实模型连接、真实用户试用、弱网和手机键盘展开仍需实测；CI 不调用第三方模型。

## 0.1.1 · 2026-11-29

- 新增独立模型设置页 `/app/settings/ai`：OpenAI 兼容 Base URL、模型名、Key；Key 以 Fernet 密文本机保存，页面只显示末四位。
- 保存配置不请求模型；测试连接才发一次最小请求，失败码进页面。
- AI 助手改为真实模型适配器：只提出字段候选，每条标“待确认”；无模型/超时/JSON 错误保留原文，不再用本地规则假装 AI。
- CI 使用 `set -o pipefail`，pytest 失败码不被 `tee` 吞掉；同提交 JUnit 写入 job summary 和公开日志。
- 边界：真实模型连接与真实用户试用仍需你用自己的 Key/真实任务验证；不以开发者 Key 代验。

## 0.1.0 · 2026-11-28

- 首个可运行版本：两段 CSV 的失物候选字段核对器、Web 工作台、SQLite 持久化与导出；数据落在旧 `records` 单表。
- 旧调用面在 0.1.2 中保留为 `/legacy`、`/app/run` 和 `demo`。
