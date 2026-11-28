# Esteira de acessos da Nimbus

Uma API em Python que recebe pedidos de admissão e desligamento em texto livre e os transforma exatamente nos acessos que a política prevê. Cada acesso é criado uma única vez e o que é sensível só entra com aprovação do gestor. A solução usa **Google ADK 2.2.0** (`Workflow`, `LlmAgent` com `output_schema`, `RequestInput`, `JoinNode`, `RetryConfig`, `App`, `Runner` e plugin) e consulta o diretório da empresa pelo **servidor MCP**.

> O modelo lê o pedido, a política decide o acesso e o código garante que ele aconteça uma vez só.

O projeto foi desenvolvido com SDD (Spec-Driven Development), usando as skills de `.claude/skills/`, que vêm de `devfullcycle/mba-ia-videomax-harness-scaffold`. PRD, spec, plano, contrato e relatório de avaliação estão em [`docs/sdd/`](docs/sdd/README.md).

Enunciado do exercício na plataforma Full Cycle: [Acesso na medida: a esteira de acessos da Nimbus](https://plataforma.fullcycle.com.br/courses/a091b0fe-a5c6-4287-a3d3-1ec61defcfd3/413/224/266/conteudos?projeto=70&fase=313).

## Arquitetura

### Visão geral

```
RH / gestor ──HTTP──▶ esteira/api.py (FastAPI :8000)
                         │
                         ▼
                 esteira/servico.py ── Runner(App(root_agent=Workflow, plugins=[AuditoriaPlugin]))
                         │                     │ SqliteSessionService (var/esteira-sessoes.db)
                         ▼                     ▼
                 esteira/workflow.py  ── nós de código + 1 LlmAgent
                    │            │             │
          MCP (8765/mcp)   politica.json   sistemas simulados (8100)
       esteira/diretorio.py esteira/politica.py esteira/sistemas.py
                                               │
                         esteira/trilha.py + esteira/pedidos.py (var/esteira.db)
```

### O grafo do workflow ([`esteira/workflow.py`](esteira/workflow.py), `criar_workflow`)

```
START → preparar → interpretador (LlmAgent) → validar
  validar ─faltante──────▶ perguntar_rh ──▶ preparar          (ciclo de perguntas ao RH)
  validar ─reinterpretar─▶ interpretador                       (o modelo devolveu vazio)
  validar ─admissao──────▶ calcular ─┬▶ prov_email ──┐
                                     ├▶ prov_github ─┤
                                     ├▶ prov_chat ───┼▶ juntar_admissao ─┐
                                     ├▶ prov_nuvem ──┤                   │
                                     └▶ aprovar_sensiveis ▶ prov_sensiveis ┘   ├▶ concluir
  validar ─desligamento──▶ planejar_revogacao ─┬▶ rev_email ──┐            │
                                               ├▶ rev_github ─┼▶ juntar_desligamento
                                               ├▶ rev_chat ───┤
                                               └▶ rev_nuvem ──┘
```

| Nó | Tipo | O que faz e por quê |
|---|---|---|
| `preparar` | código | Guarda o texto, acrescenta as respostas do RH e consulta `listar_times` e `listar_cargos` no MCP para montar a entrada do agente. Com o catálogo real na entrada, o modelo devolve ids em vez de adivinhar grafias. |
| `interpretador` | `LlmAgent` (`single_turn`, `output_schema=PedidoExtraido`) | Único uso do modelo. Só extrai tipo, pessoa, time, cargo e nível. Não tem ferramentas, não vê a política, e seu schema não tem campo de acesso. Tem `RetryConfig` para erros da API do Gemini. |
| `validar` | código | Confere tudo no MCP (`consultar_time`, `listar_cargos`, `consultar_colaborador`), gera o e-mail e grava o pedido estruturado na trilha. Decide a rota de forma determinística: `faltante`, `reinterpretar`, `admissao` ou `desligamento`. |
| `perguntar_rh` | código + `RequestInput`, `rerun_on_resume=False` | Pausa e pergunta ao RH. A resposta vira a saída do nó e volta para `preparar`. É um ciclo do grafo, que se repete enquanto faltar dado ou o dado não existir. |
| `calcular` | código | Aplica `dados/politica.json` ao time e ao nível conferidos e separa os sensíveis. |
| `prov_email`, `prov_github`, `prov_chat`, `prov_nuvem` | código + `RetryConfig` | Um ramo por sistema, todos disparados juntos (fan-out). Cada ramo lê o estado antes de escrever. |
| `aprovar_sensiveis` | código + `RequestInput`, `rerun_on_resume=False` | Pede aprovação ao gestor do time. Por ser um ramo irmão, a pausa não bloqueia os quatro `prov_*`. Sem sensíveis, conclui na hora. |
| `prov_sensiveis` | código + `RetryConfig` | Cria os sensíveis apenas se `aprovado is True`, com GitHub e nuvem em paralelo (`asyncio.gather`). |
| `juntar_admissao`, `juntar_desligamento` | `JoinNode` | Esperam todos os predecessores. O pedido só conclui quando todos os sistemas terminam. |
| `planejar_revogacao` | código + `RetryConfig` | Calcula o universo da política (todos os times, canais e papéis, inclusive sensíveis) e lê o inventário atual da pessoa. |
| `rev_email`, `rev_github`, `rev_chat`, `rev_nuvem` | código + `RetryConfig` (40 tentativas) | Revogam em paralelo e insistem até concluir. |
| `concluir` | código | Consolida `acessos.criados` e `acessos.revogados`. |

### Por que essas escolhas

- **Um nó por sistema em vez de um nó que provisiona tudo.** O paralelismo fica no grafo, e não num `gather` escondido, e cada sistema tem sua própria política de repetição. A falha de um sistema reexecuta só aquele ramo.
- **Aprovação como ramo irmão.** Um nó que espera resposta humana pausa só o próprio ramo. Os não sensíveis terminam antes de a chamada HTTP devolver `aguardando_resposta`.
- **Validação em código, não no agente.** O enunciado permite fazer a conferência nos dois lugares, desde que passe pelo MCP. Em código ela é determinística e não depende de o modelo chamar a ferramenta certa. Modelos menores trocam cargo e nível ou devolvem vazio depois de chamar ferramentas, e `validar` barra isso.
- **`RetryConfig` no nó, e não um laço na chamada HTTP.** A repetição fica declarada no grafo e é segura porque cada execução do nó relê o estado antes de escrever (ver Garantia 3).
- **Persistência em SQLite.** `SqliteSessionService` guarda os eventos do ADK. A retomada após reinício reconstrói o estado dos nós a partir desses eventos e não reexecuta o que já concluiu. A trilha e o estado público de cada pedido ficam em `var/esteira.db`.

### API ([`esteira/api.py`](esteira/api.py))

| Rota | Respostas |
|---|---|
| `POST /pedidos` `{"texto"}` | 201 com `{pedido_id, situacao, pendencia, pedido, acessos}` |
| `POST /pedidos/{id}/respostas` `{"pendencia_id", "resposta"}` | 200 com o mesmo objeto; 404 pedido inexistente; 409 pendência inexistente ou já respondida; 422 resposta fora do formato (`{"texto"}` ou `{"aprovado": bool}`) |
| `GET /pedidos/{id}` | 200 / 404 |
| `GET /pedidos/{id}/trilha` | 200 com lista `{horario, etapa, detalhe}` em ordem / 404 |

A pendência de aprovação traz `gestor: {id, nome, email}` e `acessos_sensiveis: ["github:infraestrutura", "nuvem:deploy-producao"]`. Os acessos sempre aparecem como `sistema:recurso`.

### Limitações do ADK encontradas e como foram contornadas

1. **A saída do `LlmAgent` não chega ao plugin como saída de nó.** O Runner limpa `event.output` quando `message_as_output`. Por isso o nó `validar` grava o `pedido_estruturado` na trilha diretamente ([`esteira/workflow.py`](esteira/workflow.py), `validar`).
2. **Nó com `rerun_on_resume=False` concluído pela retomada não emite evento de saída para o plugin.** Por isso a decisão do gestor e a resposta do RH são gravadas pelo serviço no momento em que chegam ([`esteira/servico.py`](esteira/servico.py), `Esteira.responder`).
3. **Responder a uma pausa fora do `adk web`.** A resposta vai como `FunctionResponse(name="adk_request_input", id=<interrupt_id>)` em `new_message`. O Runner encontra sozinho a invocação pausada (`_resolve_invocation_id_from_fr`).
4. **O ADK registra o traceback de cada tentativa repetida.** O logger `google_adk...workflow._node_runner` foi silenciado em `esteira/api.py`. Cada tentativa continua registrada na trilha.
5. **`gemini-2.5-flash` não está mais disponível para chaves novas, e `gemini-3.8-flash` levou cerca de 300 s numa extração.** O padrão é `gemini-3.5-flash` (de 5 a 15 s por chamada). `gemini-3.5-flash-lite` (cerca de 1 s) também passou no fluxo completo e serve para desenvolver sem gastar a cota do modelo de validação.
6. **`cryptography` 50.x não tem wheel para macOS x86_64.** Por isso a dependência foi fixada em `cryptography>=44,<47`.

## Garantias

### Garantia 1: quem decide acesso é a política

- [`esteira/politica.py`](esteira/politica.py), `calcular_acessos` (linha 57): soma `todos` + `por_time[time]` + `por_nivel[nivel]` de `dados/politica.json` e separa o que está em `sensiveis`.
- [`esteira/workflow.py`](esteira/workflow.py), `calcular` (linha 196): único lugar em que os acessos de uma admissão são definidos, a partir de time e nível **já conferidos no MCP** por `validar` (linha 142).
- [`esteira/agente.py`](esteira/agente.py), `PedidoExtraido` (linha 19): o schema de saída do modelo só tem `tipo`, `pessoa`, `time`, `cargo` e `nivel`.

**Por que não depende do modelo:** o modelo não tem como expressar um acesso. A saída dele é um schema sem esse campo, ele nunca vê a política, e um time, cargo ou nível que não exista no diretório para em `validar` antes de chegar a `calcular`. Nada em `esteira/` importa `nimbus/`.

### Garantia 2: nada sensível sem o gestor

- [`esteira/workflow.py`](esteira/workflow.py), `aprovar_sensiveis` (linha 236): `RequestInput` com `payload` contendo o gestor (vindo de `consultar_time` no MCP) e os acessos sensíveis. É um ramo irmão dos quatro `prov_*` (`(n_calcular, (*provs, n_aprovar))`, linha 351).
- [`esteira/workflow.py`](esteira/workflow.py), `prov_sensiveis` (linha 255): cria somente com `aprovado is True` (linha 258). Recusa conclui sem erro.
- [`esteira/servico.py`](esteira/servico.py), `Esteira.responder` (linhas 113 a 129): aceita só a pendência aberta com aquele id. Ela é consumida antes da retomada, então uma resposta repetida recebe 409 e não muda nada. A retomada usa `FunctionResponse`, e o estado vem do `SqliteSessionService` (linha 88), o que sobrevive a `Ctrl+C`.

**Por que não depende do modelo:** a decisão é um booleano validado em código (`_validar_resposta`, linha 70), vindo da rota HTTP. O modelo não participa desse ramo.

### Garantia 3: cada acesso acontece uma vez só

- [`esteira/sistemas.py`](esteira/sistemas.py), classe `Sistemas` (linha 49): toda operação **lê antes de escrever**. As leituras não sofrem as falhas simuladas nem a espera de 800 ms.
  - E-mail: lista as contas antes do `POST`; 409 conta como "já existe".
  - GitHub: lista os membros antes do `PUT`, que já é idempotente.
  - Chat: lista os registros antes do `POST` e manda `Idempotency-Key` determinística `esteira:{email}:{canal}` (linha 131). Se a escrita gravar e responder erro, a repetição devolve o registro anterior.
  - Nuvem: sem chave de idempotência, relê as atribuições antes de **cada** `POST` (linha 140). Um 504 que gravou é visto na releitura e não é repetido.
- [`esteira/workflow.py`](esteira/workflow.py), `REPETIR_ADMISSAO` / `REPETIR_DESLIGAMENTO` (linhas 38 e 42): `RetryConfig` só para `SistemaInstavel` (503, 504 e rede). Cada repetição reexecuta o nó, que relê o estado.

**Por que não depende do modelo:** é só código HTTP determinístico. No fluxo com `chat indisponivel×3` + `nuvem grava_e_falha×1`, o registro mostra o 504 com efeito `criado` seguido de releitura e **nenhuma** chamada com efeito `duplicado`. Não existe "criar e limpar depois".

### Garantia 4: os quatro sistemas em paralelo

- [`esteira/workflow.py`](esteira/workflow.py), `criar_workflow` (linha 326): fan-out `(n_calcular, (*provs, n_aprovar))` (linha 351) e junção `((*provs, n_prov_sens), n_juntar_adm, n_concluir)` (linha 353). No desligamento, o mesmo com `tuple(revs)` (linha 354).

**Por que não depende do modelo:** a topologia está no grafo. O `Workflow` do ADK dispara os ramos como tarefas `asyncio` concorrentes e o `JoinNode` só libera `concluir` quando todos terminam. No `GET /admin/registro`, as primeiras escritas de e-mail, GitHub, chat e nuvem começam no mesmo milissegundo e terminam cerca de 800 ms depois.

### Garantia 5: desligamento não deixa sobra

- [`esteira/politica.py`](esteira/politica.py), `universo_de_recursos` (linha 79): todos os times do GitHub, canais e papéis de todos os blocos da política, inclusive sensíveis, independentemente do time da pessoa.
- [`esteira/workflow.py`](esteira/workflow.py), `planejar_revogacao` (linha 272) e `rev_*` (linhas 284 a 298), com `REPETIR_DESLIGAMENTO` (40 tentativas): o fluxo insiste até concluir.
- [`esteira/sistemas.py`](esteira/sistemas.py), `revogar_*`: só apaga onde a leitura encontrou **aquele** e-mail. `revogar_papeis` filtra pelo e-mail de novo (linha 180) e falha, para ser repetido, se ainda sobrar atribuição. O e-mail do desligado vem de `consultar_colaborador` no MCP.

**Por que não depende do modelo:** o modelo só identifica o nome. Quem diz qual é o e-mail é o diretório, e o que revogar sai da política e do estado lido dos sistemas.

### Trilha de auditoria

[`esteira/plugin.py`](esteira/plugin.py), `AuditoriaPlugin` (`on_user_message_callback` e `on_event_callback`, linha 47) e [`esteira/trilha.py`](esteira/trilha.py) gravam, por pedido e em SQLite (o que sobrevive a reinícios), as seguintes etapas:

- `pedido_recebido`
- `pedido_estruturado`, com a extração do agente e o resultado da conferência no diretório
- `pergunta_rh` / `resposta_rh`
- `politica_aplicada`
- `aprovacao_solicitada` / `decisao_gestor`
- `chamada_sistema`, com método, caminho, corpo, status e resultado de cada escrita
- `no_concluido`
- `pedido_concluido` / `pedido_falhou`

## Como rodar

### Pré-requisitos

- Python 3.12+ e [uv](https://docs.astral.sh/uv/).
- Uma chave do Google AI Studio: <https://aistudio.google.com/apikey>.

### Variáveis do `.env`

```bash
cp .env.example .env
```

| Variável | Uso |
|---|---|
| `GOOGLE_API_KEY` | chave do Google AI Studio (obrigatória) |
| `GOOGLE_GENAI_USE_VERTEXAI` | `FALSE` (usa o AI Studio) |
| `ESTEIRA_MODELO` | modelo Gemini do agente; padrão `gemini-3.5-flash` (alternativa rápida: `gemini-3.5-flash-lite`) |
| `NIMBUS_SISTEMAS_URL` | padrão `http://localhost:8100` |
| `NIMBUS_DIRETORIO_URL` | padrão `http://localhost:8765/mcp` |

### Subir tudo (três terminais, a partir da raiz do projeto)

```bash
uv sync
uv run nimbus-sistemas     # terminal 1: sistemas simulados em http://localhost:8100
uv run nimbus-diretorio    # terminal 2: diretório MCP em http://localhost:8765/mcp
uv run esteira-api         # terminal 3: API em http://localhost:8000
```

Para parar, use `Ctrl+C` em cada terminal. Pedidos pendentes e trilhas ficam em `var/` e continuam lá ao subir a API de novo com o mesmo comando.

### Exemplo

```bash
curl -s -XPOST localhost:8100/admin/reset
curl -s -XPOST localhost:8000/pedidos -H 'content-type: application/json' \
  -d '{"texto": "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04."}'
# → situacao "aguardando_resposta", pendencia.tipo "aprovacao", gestor Sofia Arantes
curl -s -XPOST localhost:8000/pedidos/<pedido_id>/respostas -H 'content-type: application/json' \
  -d '{"pendencia_id": "<pendencia.id>", "resposta": {"aprovado": false}}'
uv run nimbus-verificar --pessoa beatriz.nunes@nimbus.dev --time plataforma --cargo engenheiro-de-software --nivel senior --sem-sensiveis
```

Para começar do zero: pare a API, apague `var/esteira.db` e `var/esteira-sessoes.db` e chame `POST /admin/reset`.
