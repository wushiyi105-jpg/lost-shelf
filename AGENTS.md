# AGENTS

本仓遵守 `docs/PRODUCT_STANDARD.md`（《新项目立项与商用交付标准 v1.3》）。

- 业务规则只在 `domain/` 的纯函数；Web、CLI、导出共用 `app/service.py` 的工作台、详情和 `build_exports()`。
- 公开货架只能使用 `domain/shelf.item_public_view()` 的白名单字段；私有特征不得进入 `/shelf`、公开 CSV 或 AI 输入。
- 交割前必须由工作人员核验私有特征；不要绕过 `handover_block_reason()` 和数据库事务里的状态检查。
- 助手只给公开字段草稿，用户确认后走失物报告表单；不把模型输出直接写正式记录。
- 第三方参考只记思路，不复制代码、历史或整套界面。
- 提交前：`uv run ruff check .`、`uv run pytest`；发布前还要跑空库迁移、`export`、Docker health 和截图。
