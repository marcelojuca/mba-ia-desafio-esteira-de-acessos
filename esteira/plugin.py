"""Plugin ADK que leva os eventos do workflow para a trilha de auditoria.

Registra: a mensagem que abre o pedido, cada resposta humana recebida, cada
pausa (pergunta ao RH ou aprovação pedida ao gestor) e a saída de cada nó de
código.

Limitação do ADK: a saída do LlmAgent não chega aqui como saída de nó (o
Runner limpa `event.output` quando o conteúdo da mensagem é a saída). Por isso
o pedido estruturado é gravado pelo próprio nó `validar`. Do mesmo modo, um nó
com `rerun_on_resume=False` concluído pela retomada não emite evento de saída
para o plugin; por isso a decisão do gestor e a resposta do RH são gravadas
pelo serviço (`esteira/servico.py`) no momento em que chegam.
"""

from typing import Any

from google.adk.plugins.base_plugin import BasePlugin

from esteira import trilha

PEDIDO_DE_ENTRADA = "adk_request_input"
IGNORAR = {"interpretador", "perguntar_rh", "esteira_de_acessos", "juntar_admissao", "juntar_desligamento"}


def _nome_do_no(caminho: str | None) -> str:
    if not caminho:
        return ""
    return caminho.split("/")[-1].split("@")[0]


class AuditoriaPlugin(BasePlugin):
    def __init__(self) -> None:
        super().__init__(name="auditoria")

    async def on_user_message_callback(self, *, invocation_context: Any, user_message: Any) -> None:
        pedido_id = invocation_context.session.id
        for parte in user_message.parts or []:
            if parte.text:
                trilha.registrar(pedido_id, "pedido_recebido", {"texto": parte.text})
            if parte.function_response:
                trilha.registrar(pedido_id, "resposta_recebida", {
                    "pendencia_id": parte.function_response.id,
                    "resposta": parte.function_response.response,
                })
        return None

    async def on_event_callback(self, *, invocation_context: Any, event: Any) -> None:
        pedido_id = invocation_context.session.id
        for chamada in event.get_function_calls():
            if chamada.name != PEDIDO_DE_ENTRADA:
                continue
            payload = (chamada.args or {}).get("payload") or {}
            etapa = "aprovacao_solicitada" if payload.get("tipo") == "aprovacao" else "pergunta_rh"
            trilha.registrar(pedido_id, etapa, {"pendencia_id": chamada.id, **payload})
        if event.output is None or event.partial:
            return None
        no = _nome_do_no(event.node_info.path)
        if no in IGNORAR or not no:
            return None
        if no == "aprovar_sensiveis":
            if event.output.get("aplicavel") is False:
                trilha.registrar(pedido_id, "sem_sensiveis", {"detalhe": "perfil sem acessos sensíveis; nenhuma aprovação necessária"})
        elif no == "concluir":
            trilha.registrar(pedido_id, "pedido_concluido", event.output)
        else:
            trilha.registrar(pedido_id, "no_concluido", {"no": no, "saida": event.output})
        return None
