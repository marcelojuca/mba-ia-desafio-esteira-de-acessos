"""API HTTP da esteira de acessos, em http://localhost:8000."""

import logging
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from esteira.config import API_HOST, API_PORTA
from esteira.servico import Esteira, PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# O ADK registra o traceback completo de cada tentativa repetida; a trilha já guarda cada chamada.
logging.getLogger("google_adk.google.adk.workflow._node_runner").setLevel(logging.CRITICAL)

app = FastAPI(title="Esteira de acessos da Nimbus")
esteira = Esteira()


class NovoPedido(BaseModel):
    texto: str = Field(min_length=1)


class Resposta(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any]


def _nao_encontrado(pedido_id: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"pedido não encontrado: {pedido_id}")


@app.post("/pedidos", status_code=201)
async def abrir_pedido(corpo: NovoPedido) -> dict[str, Any]:
    return await esteira.abrir(corpo.texto)


@app.post("/pedidos/{pedido_id}/respostas")
async def responder(pedido_id: str, corpo: Resposta) -> Any:
    try:
        return await esteira.responder(pedido_id, corpo.pendencia_id, corpo.resposta)
    except PedidoNaoEncontrado:
        raise _nao_encontrado(pedido_id)
    except PendenciaInexistente as erro:
        return JSONResponse(status_code=409, content={"erro": str(erro)})
    except RespostaInvalida as erro:
        return JSONResponse(status_code=422, content={"erro": str(erro)})


@app.get("/pedidos/{pedido_id}")
async def consultar(pedido_id: str) -> dict[str, Any]:
    try:
        return esteira.consultar(pedido_id)
    except PedidoNaoEncontrado:
        raise _nao_encontrado(pedido_id)


@app.get("/pedidos/{pedido_id}/trilha")
async def consultar_trilha(pedido_id: str) -> list[dict[str, Any]]:
    try:
        return esteira.trilha(pedido_id)
    except PedidoNaoEncontrado:
        raise _nao_encontrado(pedido_id)


def main() -> None:
    uvicorn.run(app, host=API_HOST, port=API_PORTA)


if __name__ == "__main__":
    main()
