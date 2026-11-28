"""Estado público de cada pedido (o objeto que a API devolve), persistido em SQLite."""

import json
import sqlite3
from contextlib import closing
from typing import Any

from esteira.config import BANCO_ESTEIRA, PASTA_VAR
from esteira.trilha import agora

CAMPOS = ("situacao", "pendencia", "pedido", "acessos")


def _conectar() -> sqlite3.Connection:
    PASTA_VAR.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(BANCO_ESTEIRA, timeout=10)


def iniciar() -> None:
    with closing(_conectar()) as conexao, conexao:
        conexao.execute(
            """CREATE TABLE IF NOT EXISTS pedidos (
                pedido_id TEXT PRIMARY KEY,
                situacao TEXT NOT NULL,
                pendencia TEXT,
                pedido TEXT,
                acessos TEXT,
                atualizado_em TEXT NOT NULL
            )"""
        )


def salvar(objeto: dict[str, Any]) -> None:
    with closing(_conectar()) as conexao, conexao:
        conexao.execute(
            """INSERT INTO pedidos (pedido_id, situacao, pendencia, pedido, acessos, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(pedido_id) DO UPDATE SET situacao=excluded.situacao, pendencia=excluded.pendencia,
               pedido=excluded.pedido, acessos=excluded.acessos, atualizado_em=excluded.atualizado_em""",
            (
                objeto["pedido_id"],
                objeto["situacao"],
                json.dumps(objeto["pendencia"], ensure_ascii=False),
                json.dumps(objeto["pedido"], ensure_ascii=False),
                json.dumps(objeto["acessos"], ensure_ascii=False),
                agora(),
            ),
        )


def obter(pedido_id: str) -> dict[str, Any] | None:
    with closing(_conectar()) as conexao:
        linha = conexao.execute(
            "SELECT pedido_id, situacao, pendencia, pedido, acessos FROM pedidos WHERE pedido_id = ?", (pedido_id,)
        ).fetchone()
    if linha is None:
        return None
    return {
        "pedido_id": linha[0],
        "situacao": linha[1],
        "pendencia": json.loads(linha[2]),
        "pedido": json.loads(linha[3]),
        "acessos": json.loads(linha[4]),
    }
