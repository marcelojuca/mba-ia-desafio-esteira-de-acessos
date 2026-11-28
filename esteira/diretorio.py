"""Cliente do diretório da Nimbus, sempre pelo servidor MCP (nunca lendo o arquivo).

Cada chamada abre uma sessão MCP curta sobre streamable HTTP. O servidor
registra a consulta em `var/diretorio-consultas.log`.
"""

import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from esteira.config import DIRETORIO_URL


class DiretorioIndisponivel(RuntimeError):
    pass


async def _chamar(ferramenta: str, argumentos: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        async with streamablehttp_client(DIRETORIO_URL) as (leitura, escrita, _):
            async with ClientSession(leitura, escrita) as sessao:
                await sessao.initialize()
                resultado = await sessao.call_tool(ferramenta, argumentos or {})
    except Exception as erro:  # noqa: BLE001 - qualquer falha de transporte vira indisponibilidade
        raise DiretorioIndisponivel(f"diretório MCP em {DIRETORIO_URL} falhou em {ferramenta}: {erro}") from erro
    if resultado.isError:
        raise DiretorioIndisponivel(f"ferramenta {ferramenta} devolveu erro: {resultado.content}")
    if resultado.structuredContent is not None:
        dados = resultado.structuredContent
        return dados.get("result", dados) if set(dados) == {"result"} else dados
    texto = "".join(getattr(c, "text", "") for c in resultado.content)
    return json.loads(texto)


async def listar_times() -> list[dict[str, Any]]:
    return (await _chamar("listar_times"))["times"]


async def consultar_time(nome_ou_id: str) -> dict[str, Any] | None:
    dados = await _chamar("consultar_time", {"nome_ou_id": nome_ou_id})
    return dados if dados.get("encontrado") else None


async def listar_cargos() -> dict[str, Any]:
    """Devolve {'cargos': [{id, nome}], 'niveis': [...]}."""
    return await _chamar("listar_cargos")


async def consultar_colaborador(nome_ou_email: str) -> dict[str, Any] | None:
    dados = await _chamar("consultar_colaborador", {"nome_ou_email": nome_ou_email})
    return dados if dados.get("encontrado") else None
