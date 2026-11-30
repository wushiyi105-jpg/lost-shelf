# 变更记录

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
