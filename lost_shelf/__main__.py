"""CLI 入口：python -m lost_shelf web / demo / seed / export / doctor。"""

from __future__ import annotations

import json
from pathlib import Path

import typer
import uvicorn

from lost_shelf.adapters.db import init_db, reset_database, seed_database
from lost_shelf.app.service import build_exports, doctor, execute, workbench
from lost_shelf.iface.config import PRODUCT

app = typer.Typer(help="Lost Shelf：失物柜公开货架、私有核验与交割")


@app.command()
def web(host: str = "127.0.0.1", port: int = 8000) -> None:
    """启动 Web 工作台。"""
    init_db()
    uvicorn.run("lost_shelf.iface.web:app", host=host, port=port, reload=False)


@app.command()
def demo(json_out: bool = False) -> None:
    """用旧版样例跑一次 CSV 核对，保留 v0.1.0/v0.1.1 的调用。"""
    data = execute(PRODUCT["legacy_sample"])
    if json_out:
        typer.echo(json.dumps(data["result"], ensure_ascii=False, indent=2))
        return
    typer.echo(data["result"]["summary"])
    for section in data["result"]["sections"]:
        typer.echo(f"\n## {section['heading']}")
        if section.get("type") == "table":
            for row in section["rows"]:
                typer.echo(" | ".join(str(v) for v in row))
        elif section.get("type") == "list":
            for item in section["items"]:
                typer.echo(f"- {item}")


@app.command()
def seed(reset: bool = typer.Option(False, "--reset", help="重建所有业务表（会清空本地数据）")) -> None:
    """建库并写入八件失物、六份报告和一个已交割样本。"""
    init_db(seed=False)
    if reset:
        reset_database()
    else:
        seed_database()
    typer.echo(json.dumps(doctor(), ensure_ascii=False, indent=2))


@app.command()
def export(out_dir: Path = typer.Option(Path("examples"), "--out-dir", help="导出目录")) -> None:
    """生成 CSV、交割单、校验清单和 ZIP 目录。"""
    init_db()
    result = build_exports(out_dir)
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def doctor_cmd() -> None:
    """检查数据库、种子数量和版本。"""
    init_db()
    typer.echo(json.dumps(doctor(), ensure_ascii=False, indent=2))


app.command("doctor")(doctor_cmd)


@app.command()
def summary() -> None:
    """打印当前柜面的业务计数。"""
    init_db()
    data = workbench()
    typer.echo(json.dumps({"counts": data["counts"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    app()
