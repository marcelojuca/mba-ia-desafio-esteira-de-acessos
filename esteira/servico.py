"""Execução personalizada do workflow: abre pedidos, pausa e retoma pelo Runner.

Cada pedido é uma sessão ADK (session_id = pedido_id) guardada em SQLite. Uma
chamada roda o workflow até ele concluir ou parar num `RequestInput`. A
resposta humana volta como `FunctionResponse(name="adk_request_input")` com o
id da pendência; o Runner localiza a invocação pausada nos eventos da sessão e
o workflow continua de onde parou, sem reexecutar os nós já concluídos. Como
tudo está no banco, isso vale também depois de reiniciar a API.
"""

import logging
import uuid
from typing import Any

from google.adk.apps.app import App
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from esteira import pedidos, trilha
from esteira.config import BANCO_SESSOES, NOME_APP, PASTA_VAR, USUARIO_RH
from esteira.plugin import PEDIDO_DE_ENTRADA, AuditoriaPlugin
from esteira.politica import Acessos
from esteira.workflow import criar_workflow

log = logging.getLogger("esteira")


CAMPOS_PEDIDO = ("tipo", "pessoa", "time", "cargo", "nivel")


def _pedido_publico(estado: dict[str, Any]) -> dict[str, Any] | None:
    pedido = estado.get("pedido")
    if not pedido:
        return None
    return {campo: pedido.get(campo) for campo in CAMPOS_PEDIDO}


def _acessos(estado: dict[str, Any], pendencia: dict[str, Any] | None) -> dict[str, list[str]]:
    if estado.get("acessos"):
        return estado["acessos"]
    plano = estado.get("plano")
    if pendencia and pendencia["tipo"] == "aprovacao" and plano:
        # Os ramos não sensíveis já terminaram quando a pausa do gestor chega aqui.
        return {"criados": Acessos.de_dict(plano["comuns"]).rotulos(plano["email"]), "revogados": []}
    return {"criados": [], "revogados": []}


class PedidoNaoEncontrado(LookupError):
    pass


class PendenciaInexistente(LookupError):
    pass


class RespostaInvalida(ValueError):
    pass


def _pendencia(chamada: types.FunctionCall) -> dict[str, Any]:
    args = chamada.args or {}
    payload = dict(args.get("payload") or {})
    pendencia = {"id": chamada.id, "tipo": payload.pop("tipo", "dado_faltante"), "mensagem": args.get("message")}
    pendencia.update(payload)
    pendencia["mensagem"] = pendencia.get("mensagem") or args.get("message")
    return pendencia


def _validar_resposta(pendencia: dict[str, Any], resposta: Any) -> dict[str, Any]:
    if not isinstance(resposta, dict):
        raise RespostaInvalida(f"resposta deve ser um objeto JSON, recebido: {resposta!r}")
    if pendencia["tipo"] == "aprovacao":
        if not isinstance(resposta.get("aprovado"), bool):
            raise RespostaInvalida(f'aprovação espera {{"aprovado": true|false}}, recebido: {resposta!r}')
        return {"aprovado": resposta["aprovado"]}
    texto = resposta.get("texto")
    if not isinstance(texto, str) or not texto.strip():
        raise RespostaInvalida(f'dado faltante espera {{"texto": "..."}}, recebido: {resposta!r}')
    return {"texto": texto.strip()}


class Esteira:
    def __init__(self) -> None:
        PASTA_VAR.mkdir(parents=True, exist_ok=True)
        trilha.iniciar()
        pedidos.iniciar()
        self.sessoes = SqliteSessionService(str(BANCO_SESSOES))
        app = App(name=NOME_APP, root_agent=criar_workflow(), plugins=[AuditoriaPlugin()])
        self.runner = Runner(app=app, session_service=self.sessoes)

    async def abrir(self, texto: str) -> dict[str, Any]:
        pedido_id = uuid.uuid4().hex
        await self.sessoes.create_session(app_name=NOME_APP, user_id=USUARIO_RH, session_id=pedido_id)
        pedidos.salvar({"pedido_id": pedido_id, "situacao": "aguardando_resposta", "pendencia": None,
                        "pedido": None, "acessos": {"criados": [], "revogados": []}})
        mensagem = types.Content(role="user", parts=[types.Part(text=texto)])
        return await self._executar(pedido_id, mensagem)

    def consultar(self, pedido_id: str) -> dict[str, Any]:
        objeto = pedidos.obter(pedido_id)
        if objeto is None:
            raise PedidoNaoEncontrado(pedido_id)
        return objeto

    def trilha(self, pedido_id: str) -> list[dict[str, Any]]:
        self.consultar(pedido_id)
        return trilha.listar(pedido_id)

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: Any) -> dict[str, Any]:
        atual = self.consultar(pedido_id)
        pendencia = atual["pendencia"]
        if pendencia is None or pendencia.get("id") != pendencia_id:
            raise PendenciaInexistente(f"o pedido {pedido_id} não tem pendência aberta com id {pendencia_id!r}")
        valor = _validar_resposta(pendencia, resposta)
        if pendencia["tipo"] == "aprovacao":
            trilha.registrar(pedido_id, "decisao_gestor", {
                "pendencia_id": pendencia_id,
                "decisao": "aprovado" if valor["aprovado"] else "recusado",
                "gestor": pendencia.get("gestor"),
                "acessos_sensiveis": pendencia.get("acessos_sensiveis"),
            })
        else:
            trilha.registrar(pedido_id, "resposta_rh", {
                "pendencia_id": pendencia_id, "pergunta": pendencia.get("mensagem"), "resposta": valor["texto"],
            })
        # Consome a pendência antes de retomar: uma segunda resposta igual recebe 409.
        pedidos.salvar({**atual, "pendencia": None})
        mensagem = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
            id=pendencia_id, name=PEDIDO_DE_ENTRADA, response=valor,
        ))])
        return await self._executar(pedido_id, mensagem)

    async def _executar(self, pedido_id: str, mensagem: types.Content) -> dict[str, Any]:
        pausas: list[types.FunctionCall] = []
        erro: Exception | None = None
        try:
            async for evento in self.runner.run_async(user_id=USUARIO_RH, session_id=pedido_id, new_message=mensagem):
                pausas += [c for c in evento.get_function_calls() if c.name == PEDIDO_DE_ENTRADA]
        except Exception as falha:  # noqa: BLE001 - qualquer falha vira situação "falhou" com trilha
            log.exception("pedido %s falhou", pedido_id)
            erro = falha
        sessao = await self.sessoes.get_session(app_name=NOME_APP, user_id=USUARIO_RH, session_id=pedido_id)
        estado = sessao.state if sessao else {}
        objeto = {
            "pedido_id": pedido_id,
            "situacao": "concluido",
            "pendencia": None,
            "pedido": _pedido_publico(estado),
            "acessos": {"criados": [], "revogados": []},
        }
        if erro is not None:
            objeto["situacao"] = "falhou"
            trilha.registrar(pedido_id, "pedido_falhou", {"erro": f"{type(erro).__name__}: {erro}"})
        elif pausas:
            objeto["situacao"] = "aguardando_resposta"
            objeto["pendencia"] = _pendencia(pausas[-1])
        elif not estado.get("acessos"):
            objeto["situacao"] = "falhou"
            trilha.registrar(pedido_id, "pedido_falhou", {"erro": "workflow terminou sem concluir nem pausar"})
        objeto["acessos"] = _acessos(estado, objeto["pendencia"])
        pedidos.salvar(objeto)
        return objeto
