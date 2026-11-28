"""Workflow da esteira de acessos (Google ADK 2.x).

Grafo:

  START → preparar → interpretador (LlmAgent) → validar
    validar ─faltante──────→ perguntar_rh → preparar            (ciclo de perguntas ao RH)
    validar ─reinterpretar─→ interpretador                       (saída vazia do modelo)
    validar ─admissao──────→ calcular_acessos → prov_email ┐
                                              → prov_github├→ juntar_admissao ┐
                                              → prov_chat  │                  │
                                              → prov_nuvem ┘                  ├→ concluir
                                              → aprovar_sensiveis → prov_sensiveis ┘ (entra na junção)
    validar ─desligamento──→ planejar_revogacao → rev_email|rev_github|rev_chat|rev_nuvem
                                              → juntar_desligamento → concluir

Só `interpretador` usa o modelo. Tudo que decide ou executa acesso é nó de código.
"""

import asyncio
import uuid
from typing import Any

from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.workflow import FunctionNode, JoinNode, RetryConfig, Workflow
from google.genai import types

from esteira import diretorio, trilha
from esteira.agente import PedidoExtraido, criar_interpretador
from esteira.nomes import como_id, gerar_email, partes_do_nome
from esteira.politica import Acessos, calcular_acessos, universo_de_recursos
from esteira.sistemas import Resultado, Sistemas

MAX_TENTATIVAS_AGENTE = 3

# Política de repetição dos ramos de sistema (Garantia 3). Só falhas transitórias
# (503, 504, rede) são repetidas; cada repetição relê o estado antes de escrever.
REPETIR_ADMISSAO = RetryConfig(
    max_attempts=12, initial_delay=0.5, max_delay=4.0, backoff_factor=2.0, exceptions=["SistemaInstavel"]
)
# No desligamento o fluxo insiste até concluir (Garantia 5).
REPETIR_DESLIGAMENTO = RetryConfig(
    max_attempts=40, initial_delay=0.5, max_delay=5.0, backoff_factor=2.0, exceptions=["SistemaInstavel"]
)


def _pedido_id(ctx: Any) -> str:
    return ctx.session.id


# ---------------------------------------------------------------- interpretação


async def preparar(ctx: Any, node_input: Any) -> str:
    """Monta a entrada do agente: catálogo do diretório (MCP) + pedido + perguntas e respostas."""
    if isinstance(node_input, types.Content):
        ctx.state["texto"] = "".join(p.text or "" for p in node_input.parts or [])
        ctx.state["conversa"] = []
    else:
        conversa = list(ctx.state.get("conversa", []))
        conversa.append({"pergunta": ctx.state.get("pergunta"), "resposta": (node_input or {}).get("texto", "")})
        ctx.state["conversa"] = conversa
    times = await diretorio.listar_times()
    cargos = await diretorio.listar_cargos()
    linhas = ["CATÁLOGO DO DIRETÓRIO"]
    linhas.append("Times (id: nome): " + "; ".join(f"{t['id']}: {t['nome']}" for t in times))
    linhas.append("Cargos (id: nome): " + "; ".join(f"{c['id']}: {c['nome']}" for c in cargos["cargos"]))
    linhas.append("Níveis: " + ", ".join(cargos["niveis"]))
    linhas += ["", "PEDIDO ORIGINAL", ctx.state["texto"]]
    for i, troca in enumerate(ctx.state["conversa"], start=1):
        linhas += ["", f"PERGUNTA {i} AO RH: {troca['pergunta']}", f"RESPOSTA {i} DO RH: {troca['resposta']}"]
    prompt = "\n".join(linhas)
    ctx.state["prompt"] = prompt
    ctx.state["tentativas_agente"] = 0
    return prompt


def _casar(valor: str | None, opcoes: list[dict[str, str]]) -> str | None:
    """Confere um valor extraído contra a lista do diretório, por id ou nome."""
    if not valor:
        return None
    procurado = como_id(valor)
    for opcao in opcoes:
        if procurado in (como_id(opcao["id"]), como_id(opcao["nome"])):
            return opcao["id"]
    return None


async def _validar_admissao(extraido: PedidoExtraido) -> tuple[dict[str, Any], list[str]]:
    problemas: list[str] = []
    pessoa = extraido.pessoa
    dados: dict[str, Any] = {"tipo": "admissao", "pessoa": pessoa, "time": None, "cargo": None, "nivel": None}
    if pessoa and len(partes_do_nome(pessoa)) < 2:
        problemas.append(f"Qual é o nome completo (nome e sobrenome) de {pessoa}?")
    quem = pessoa or "a pessoa"
    times = await diretorio.listar_times()
    nomes_times = ", ".join(t["nome"] for t in times)
    if not extraido.time:
        problemas.append(f"Qual é o time de {quem}? Times do diretório: {nomes_times}.")
    else:
        time = await diretorio.consultar_time(extraido.time)
        if time is None:
            time_id = _casar(extraido.time, times)
            time = await diretorio.consultar_time(time_id) if time_id else None
        if time is None:
            problemas.append(f"O time \"{extraido.time}\" não existe no diretório. Qual é o time de {quem}? Times do diretório: {nomes_times}.")
        else:
            dados["time"] = time["id"]
            dados["gestor"] = time["gestor"]
    catalogo = await diretorio.listar_cargos()
    cargo = _casar(extraido.cargo, catalogo["cargos"])
    nomes_cargos = ", ".join(c["nome"] for c in catalogo["cargos"])
    if not extraido.cargo:
        problemas.append(f"Qual é o cargo de {quem}? Cargos do diretório: {nomes_cargos}.")
    elif cargo is None:
        problemas.append(f"O cargo \"{extraido.cargo}\" não existe no diretório. Qual é o cargo de {quem}? Cargos: {nomes_cargos}.")
    dados["cargo"] = cargo
    niveis = [{"id": n, "nome": n} for n in catalogo["niveis"]]
    nivel = _casar(extraido.nivel, niveis)
    if not extraido.nivel:
        problemas.append(f"Qual é o nível de {quem}? Níveis: {', '.join(catalogo['niveis'])}.")
    elif nivel is None:
        problemas.append(f"O nível \"{extraido.nivel}\" não existe no diretório. Qual é o nível de {quem}? Níveis: {', '.join(catalogo['niveis'])}.")
    dados["nivel"] = nivel
    if not problemas and pessoa:
        dados["email"] = gerar_email(pessoa)
    return dados, problemas


async def _validar_desligamento(extraido: PedidoExtraido) -> tuple[dict[str, Any], list[str]]:
    dados: dict[str, Any] = {"tipo": "desligamento", "pessoa": extraido.pessoa, "time": None, "cargo": None, "nivel": None}
    colaborador = await diretorio.consultar_colaborador(extraido.pessoa or "")
    if colaborador is None:
        return dados, [f"Não encontrei \"{extraido.pessoa}\" no diretório. Qual é o nome completo ou o e-mail da pessoa a desligar?"]
    dados.update(
        pessoa=colaborador["nome"], time=colaborador["time"], cargo=colaborador["cargo"],
        nivel=colaborador["nivel"], email=colaborador["email"],
    )
    return dados, []


async def validar(ctx: Any, node_input: Any) -> Event:
    """Confere no diretório (MCP) tudo o que o agente extraiu. Nada é criado antes daqui."""
    pedido_id = _pedido_id(ctx)
    if not isinstance(node_input, dict):
        tentativas = int(ctx.state.get("tentativas_agente", 0)) + 1
        ctx.state["tentativas_agente"] = tentativas
        trilha.registrar(pedido_id, "agente_sem_resposta", {"tentativa": tentativas, "saida": node_input})
        if tentativas >= MAX_TENTATIVAS_AGENTE:
            raise RuntimeError(f"o agente não devolveu pedido estruturado após {tentativas} tentativas")
        return Event(output=ctx.state["prompt"], route="reinterpretar")

    extraido = PedidoExtraido.model_validate(node_input)
    problemas: list[str] = []
    if extraido.tipo is None:
        problemas.append("O pedido é de admissão ou de desligamento?")
    if not extraido.pessoa:
        problemas.append("Qual é o nome completo da pessoa?")
    dados: dict[str, Any] = {"tipo": extraido.tipo, "pessoa": extraido.pessoa, "time": None, "cargo": None, "nivel": None}
    if not problemas and extraido.tipo == "admissao":
        dados, problemas = await _validar_admissao(extraido)
    elif not problemas:
        dados, problemas = await _validar_desligamento(extraido)

    pedido = {k: dados.get(k) for k in ("tipo", "pessoa", "time", "cargo", "nivel")}
    ctx.state["pedido"] = pedido
    trilha.registrar(pedido_id, "pedido_estruturado", {
        "extraido_pelo_agente": extraido.model_dump(),
        "conferido_no_diretorio": pedido,
        "email": dados.get("email"),
        "gestor": dados.get("gestor"),
        "pendencias": problemas,
    })
    if problemas:
        mensagem = " ".join(problemas)
        ctx.state["pergunta"] = mensagem
        return Event(output={"mensagem": mensagem}, route="faltante")
    ctx.state["email"] = dados["email"]
    ctx.state["gestor"] = dados.get("gestor")
    return Event(output={**pedido, "email": dados["email"], "gestor": dados.get("gestor")}, route=pedido["tipo"])


async def perguntar_rh(ctx: Any, node_input: Any):
    """Para o fluxo e pergunta ao RH. A resposta (retomada pela API) vira a saída do nó."""
    mensagem = node_input["mensagem"]
    yield RequestInput(
        interrupt_id=f"rh-{uuid.uuid4().hex}",
        message=mensagem,
        payload={"tipo": "dado_faltante", "mensagem": mensagem},
    )


# ---------------------------------------------------------------- admissão


async def calcular(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    """Garantia 1: os acessos saem da política, em código, a partir de time e nível conferidos."""
    comuns, sensiveis = calcular_acessos(node_input["time"], node_input["nivel"])
    plano = {
        "email": node_input["email"],
        "pessoa": node_input["pessoa"],
        "gestor": node_input["gestor"],
        "comuns": comuns.para_dict(),
        "sensiveis": sensiveis.para_dict(),
    }
    ctx.state["plano"] = plano
    trilha.registrar(_pedido_id(ctx), "politica_aplicada", {
        "time": node_input["time"], "nivel": node_input["nivel"],
        "nao_sensiveis": comuns.rotulos(node_input["email"]),
        "sensiveis": sensiveis.rotulos(node_input["email"]),
    })
    return plano


async def prov_email(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    if not node_input["comuns"]["email"]:
        return Resultado("email").para_dict()
    return (await Sistemas(_pedido_id(ctx)).garantir_conta(node_input["email"])).para_dict()


async def prov_github(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    times = node_input["comuns"]["times_github"]
    return (await Sistemas(_pedido_id(ctx)).garantir_times(node_input["email"], times)).para_dict()


async def prov_chat(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    canais = node_input["comuns"]["canais"]
    return (await Sistemas(_pedido_id(ctx)).garantir_canais(node_input["email"], canais)).para_dict()


async def prov_nuvem(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    papeis = node_input["comuns"]["papeis_nuvem"]
    return (await Sistemas(_pedido_id(ctx)).garantir_papeis(node_input["email"], papeis)).para_dict()


async def aprovar_sensiveis(ctx: Any, node_input: dict[str, Any]):
    """Garantia 2: pausa só este ramo até o gestor do time responder.

    Os quatro ramos irmãos (prov_*) seguem e criam os não sensíveis enquanto isso.
    Com rerun_on_resume=False, a resposta do gestor vira a saída do nó.
    """
    sensiveis = Acessos.de_dict(node_input["sensiveis"])
    if sensiveis.vazio():
        yield {"aplicavel": False, "aprovado": None}
        return
    gestor = node_input["gestor"]
    rotulos = sensiveis.rotulos(node_input["email"])
    yield RequestInput(
        interrupt_id=f"aprovacao-{uuid.uuid4().hex}",
        message=f"{gestor['nome']}, você aprova os acessos sensíveis {', '.join(rotulos)} para {node_input['pessoa']}?",
        payload={"tipo": "aprovacao", "gestor": gestor, "acessos_sensiveis": rotulos},
    )


async def prov_sensiveis(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    """Cria os sensíveis apenas com aprovado == True explícito; recusa ou ausência não cria nada."""
    plano = ctx.state["plano"]
    if node_input.get("aprovado") is not True:
        return {"aprovado": node_input.get("aprovado"), "feitos": [], "ja_estavam": []}
    sensiveis = Acessos.de_dict(plano["sensiveis"])
    sistemas = Sistemas(_pedido_id(ctx))
    github, nuvem = await asyncio.gather(
        sistemas.garantir_times(plano["email"], sensiveis.times_github),
        sistemas.garantir_papeis(plano["email"], sensiveis.papeis_nuvem),
    )
    return {"aprovado": True, "feitos": github.feitos + nuvem.feitos, "ja_estavam": github.ja_estavam + nuvem.ja_estavam}


# ---------------------------------------------------------------- desligamento


async def planejar_revogacao(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    """Universo da política (todos os times e canais, inclusive sensíveis) + inventário atual da pessoa."""
    universo = universo_de_recursos()
    inventario = await Sistemas(_pedido_id(ctx)).inventario(node_input["email"], universo.times_github, universo.canais)
    plano = {"email": node_input["email"], "universo": universo.para_dict(), "inventario": inventario}
    ctx.state["revogacao"] = plano
    trilha.registrar(_pedido_id(ctx), "politica_aplicada", {
        "desligamento": True, "a_revogar": Acessos.de_dict(inventario).rotulos(node_input["email"]),
    })
    return plano


async def rev_email(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    return (await Sistemas(_pedido_id(ctx)).revogar_conta(node_input["email"])).para_dict()


async def rev_github(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    times = node_input["universo"]["times_github"]
    return (await Sistemas(_pedido_id(ctx)).revogar_times(node_input["email"], times)).para_dict()


async def rev_chat(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    canais = node_input["universo"]["canais"]
    return (await Sistemas(_pedido_id(ctx)).revogar_canais(node_input["email"], canais)).para_dict()


async def rev_nuvem(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    return (await Sistemas(_pedido_id(ctx)).revogar_papeis(node_input["email"])).para_dict()


# ---------------------------------------------------------------- conclusão


async def concluir(ctx: Any, node_input: dict[str, Any]) -> dict[str, Any]:
    pedido = ctx.state["pedido"]
    email = ctx.state["email"]
    if pedido["tipo"] == "admissao":
        plano = ctx.state["plano"]
        criados = Acessos.de_dict(plano["comuns"]).rotulos(email)
        decisao = (node_input or {}).get("prov_sensiveis", {})
        if decisao.get("aprovado") is True:
            criados += Acessos.de_dict(plano["sensiveis"]).rotulos(email)
        acessos = {"criados": criados, "revogados": []}
    else:
        inventario = ctx.state["revogacao"]["inventario"]
        acessos = {"criados": [], "revogados": Acessos.de_dict(inventario).rotulos(email)}
    ctx.state["acessos"] = acessos
    return {"acessos": acessos}


def _no(func: Any, **kwargs: Any) -> FunctionNode:
    return FunctionNode(func=func, **kwargs)


def criar_workflow() -> Workflow:
    n_preparar = _no(preparar)
    n_agente = criar_interpretador()
    n_validar = _no(validar)
    n_perguntar = _no(perguntar_rh, rerun_on_resume=False)
    n_calcular = _no(calcular)
    provs = [_no(f, retry_config=REPETIR_ADMISSAO) for f in (prov_email, prov_github, prov_chat, prov_nuvem)]
    n_aprovar = _no(aprovar_sensiveis, rerun_on_resume=False)
    n_prov_sens = _no(prov_sensiveis, retry_config=REPETIR_ADMISSAO)
    n_juntar_adm = JoinNode(name="juntar_admissao")
    n_planejar = _no(planejar_revogacao, retry_config=REPETIR_DESLIGAMENTO)
    revs = [_no(f, retry_config=REPETIR_DESLIGAMENTO) for f in (rev_email, rev_github, rev_chat, rev_nuvem)]
    n_juntar_des = JoinNode(name="juntar_desligamento")
    n_concluir = _no(concluir)

    return Workflow(
        name="esteira_de_acessos",
        edges=[
            ("START", n_preparar, n_agente, n_validar, {
                "faltante": n_perguntar,
                "reinterpretar": n_agente,
                "admissao": n_calcular,
                "desligamento": n_planejar,
            }),
            (n_perguntar, n_preparar),
            (n_calcular, (*provs, n_aprovar)),
            (n_aprovar, n_prov_sens),
            ((*provs, n_prov_sens), n_juntar_adm, n_concluir),
            (n_planejar, tuple(revs), n_juntar_des, n_concluir),
        ],
    )
