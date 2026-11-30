# 参考记录

本仓从 `wushiyi105-jpg` 的空仓起步，没有 fork、没有导入上游历史、没有复制第三方整套代码或界面。以下只记录实际查阅的公开资料与借鉴点；没有读到的部分不写成已核对。

## 1. paperless-ngx · 任务对象与可追溯

- 项目：https://github.com/paperless-ngx/paperless-ngx
- 查阅时间：2026-11-28；只阅读功能说明、目录结构和与「记录 / 标签 / 对应关系」相关的公开文档，不复制源码。
- 借鉴：把「物品」「报告」「候选」「交割」拆成独立对象；每个结果能回到来源记录；状态变化保留操作痕迹。
- 本仓实现：用自有 `domain/` 规则重写失物柜，字段、页面、配色、导出和 12 个柜格种子均为独立设计；没有复用其代码或视觉资产。

## 2. FastAPI 官方全栈项目 · 工程结构

- 仓库：https://github.com/fastapi/full-stack-fastapi-template
- 许可：MIT。
- 查阅位置：`backend/app/api/`、`backend/app/tests/`、`.github/workflows/`（默认分支快照）。
- 借鉴：路由只装配输入、用例承接业务、CI 锁依赖后跑检查；测试使用临时 SQLite。
- 本仓实现：`domain/app/ports/adapters/iface` 分层，`uv sync --locked`，pytest + coverage + 空库迁移 + Docker health。

## 3. Alembic · batch 模式与旧库升级

- 文档：https://alembic.sqlalchemy.org/en/latest/batch.html
- 查阅时间：2026-12-01。
- 借鉴：SQLite 的 `render_as_batch=True`；对只有旧 `records` 表的数据库先 `stamp 0001`，再升级到 `0002`，避免直接覆盖旧数据。
- 本仓实现：`migrations/env.py` 尊重传入的 `sqlalchemy.url`；`migrations/versions/0002_lost_shelf_workbench.py` 显式建表和索引；测试在临时旧库上跑完整升级。

## 4. OpenAI 兼容 Chat Completions · 模型边界

- 文档：https://platform.openai.com/docs/api-reference/chat
- 查阅时间：2026-11-29（v0.1.1 模型设置）与 2026-12-01（公开字段白名单）。
- 借鉴：用户自填 Base URL、模型名和 Key；保存与测试分离；结构化输出用 Pydantic 校验；失败保留原文。
- 本仓实现：`lost_shelf/adapters/model_api.py` 只实现最小 `/chat/completions` 调用；提示词 `prompts/lost-shelf_extract.md` 只允许公开字段；CI 不调用第三方模型。

## 依赖许可

FastAPI（MIT）、Uvicorn（BSD-3-Clause）、Jinja2（BSD-3-Clause）、SQLAlchemy（MIT）、Alembic（MIT）、Pydantic（MIT）、Typer（MIT）、cryptography（Apache-2.0 / BSD-3-Clause）、httpx（BSD-3-Clause）。无第三方图片、字体或数据集；界面使用系统字体，柜格和图标均为 CSS 绘制。
