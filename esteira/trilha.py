"""Trilha de auditoria por pedido, persistida em SQLite (sobrevive a reinícios)."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from esteira.config import BANCO_ESTEIRA, PASTA_VAR


def _conectar() -> sqlite3.Connection:
    PASTA_VAR.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(BANCO_ESTEIRA, timeout=10)
    conexao.execute("PRAGMA journal_mode=WAL")
    return conexao


def iniciar() -> None:
    with closing(_conectar()) as conexao, conexao:
        conexao.execute(
            """CREATE TABLE IF NOT EXISTS trilha (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido_id TEXT NOT NULL,
                horario TEXT NOT NULL,
                etapa TEXT NOT NULL,
                detalhe TEXT NOT NULL
            )"""
        )
        conexao.execute("CREATE INDEX IF NOT EXISTS trilha_pedido ON trilha (pedido_id, id)")


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def registrar(pedido_id: str, etapa: str, detalhe: dict[str, Any]) -> None:
    with closing(_conectar()) as conexao, conexao:
        conexao.execute(
            "INSERT INTO trilha (pedido_id, horario, etapa, detalhe) VALUES (?, ?, ?, ?)",
            (pedido_id, agora(), etapa, json.dumps(detalhe, ensure_ascii=False, default=str)),
        )


def listar(pedido_id: str) -> list[dict[str, Any]]:
    with closing(_conectar()) as conexao:
        linhas = conexao.execute(
            "SELECT horario, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY id", (pedido_id,)
        ).fetchall()
    return [{"horario": h, "etapa": e, "detalhe": json.loads(d)} for h, e, d in linhas]
