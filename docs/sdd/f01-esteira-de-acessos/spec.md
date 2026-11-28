# Spec: F01 Esteira de acessos

*Gerado com a skill `spec-writer` a partir de [../prd.md](../prd.md) e da análise do repositório base.*

## Table of Contents

- [1. Overview](#1-overview)
- [2. Architecture Impact](#2-architecture-impact)
- [3. Workflow Graph](#3-workflow-graph)
- [4. Idempotency Strategy per System](#4-idempotency-strategy-per-system)
- [5. API](#5-api)
- [6. Data Model](#6-data-model)
- [7. Audit Trail](#7-audit-trail)
- [8. Configuration](#8-configuration)
- [9. Risks and Framework Limitations](#9-risks-and-framework-limitations)

## 1. Overview

Implementa F01.1–F01.5 do PRD em um único pacote `esteira/`, com API FastAPI na porta 8000, um `Workflow` do Google ADK 2.2.0 como nó raiz de um `App`, executado por um `Runner` com `SqliteSessionService`.

[Back to Table of Contents](#table-of-contents)

## 2. Architecture Impact

Repo único (`mba-ia-desafio-esteira-de-acessos`). Nada em `dados/`, `nimbus/` ou `testes/` muda. Novos módulos:

| Módulo | Responsabilidade |
|---|---|
| `esteira/config.py` | Único ponto que lê variáveis de ambiente (`.env`). |
| `esteira/politica.py` | Lê `dados/politica.json` e calcula acessos (determinístico). |
| `esteira/nomes.py` | Normalização de texto e geração do e-mail (R03). |
| `esteira/diretorio.py` | Cliente MCP do diretório (streamable HTTP). |
| `esteira/sistemas.py` | Clientes idempotentes dos quatro sistemas. |
| `esteira/agente.py` | `LlmAgent` interpretador com `output_schema`. |
| `esteira/workflow.py` | Nós de código, grafo, roteamento, junções e `RetryConfig`. |
| `esteira/trilha.py` | Persistência da trilha de auditoria (SQLite). |
| `esteira/plugin.py` | `BasePlugin` que grava eventos do workflow na trilha. |
| `esteira/pedidos.py` | Persistência do estado de cada pedido (SQLite). |
| `esteira/servico.py` | Execução personalizada: `Runner.run_async`, pausa e retomada. |
| `esteira/api.py` | Rotas HTTP do contrato e `main()`. |

[Back to Table of Contents](#table-of-contents)

## 3. Workflow Graph

```
START → preparar → interpretador(LlmAgent) → validar ─┬─ faltante ─→ perguntar_rh ─→ preparar (ciclo)
                                                      ├─ reinterpretar ─→ interpretador
                                                      ├─ admissao ─→ calcular_acessos ─┬→ prov_email   ─┐
                                                      │                                ├→ prov_github  ─┤
                                                      │                                ├→ prov_chat    ─┼→ juntar_admissao ─┐
                                                      │                                ├→ prov_nuvem   ─┤                   │
                                                      │                                └→ aprovar_sensiveis → prov_sensiveis ─┘ │
                                                      └─ desligamento ─→ planejar_revogacao ─┬→ rev_email  ─┐                  ├→ concluir
                                                                                             ├→ rev_github ─┼→ juntar_desligamento ─┘
                                                                                             ├→ rev_chat   ─┤
                                                                                             └→ rev_nuvem  ─┘
```

- `preparar` (código): na primeira execução guarda o texto; nas seguintes acrescenta a resposta do RH. Consulta `listar_times`/`listar_cargos` no MCP e monta a entrada do agente.
- `interpretador` (LlmAgent, `single_turn`, `output_schema=PedidoExtraido`): só extrai; não tem ferramentas de escrita nem vê a política.
- `validar` (código): confere cada campo no MCP (`consultar_time`, `listar_cargos`, `consultar_colaborador`), gera o e-mail, grava o pedido estruturado na trilha e emite a rota.
- `perguntar_rh` (código, `RequestInput`, `rerun_on_resume=False`): a resposta do RH vira a saída do nó.
- `calcular_acessos` / `planejar_revogacao` (código): aplicam a política.
- `prov_*` / `rev_*` (código, `RetryConfig`): um nó por sistema, ramos paralelos.
- `aprovar_sensiveis` (código, `RequestInput` ao gestor) → `prov_sensiveis` (código, `RetryConfig`). Por ser outro ramo, a pausa não bloqueia os quatro `prov_*`.
- `juntar_*` (`JoinNode`): espera todos os predecessores.
- `concluir` (código): consolida `acessos.criados` / `acessos.revogados`.

[Back to Table of Contents](#table-of-contents)

## 4. Idempotency Strategy per System

Todo nó de sistema **lê antes de escrever** (leituras não sofrem falhas nem esperam 800 ms) e só escreve o que falta. Em 503/504/erro de rede o nó lança `SistemaInstavel` e o `RetryConfig` do nó o executa de novo; a releitura enxerga efeitos gravados por um 504.

| Sistema | Criar | Revogar |
|---|---|---|
| E-mail | `GET` lista; `POST` só se ausente; 409 = já existe | `DELETE`; 204 e 404 = ok |
| GitHub | `GET` membros; `PUT` só se ausente (idempotente por natureza) | `DELETE` em todos os times da política onde a pessoa aparece |
| Chat | `GET` membros; `POST` só se ausente, com `Idempotency-Key` determinística `esteira:{email}:{canal}` | `DELETE` em todos os canais da política onde a pessoa aparece |
| Nuvem | `GET ?email=`; `POST` só para papéis ausentes (sem chave: a releitura é a garantia) | `GET ?email=` e `DELETE` de cada id; 404 = ok |

[Back to Table of Contents](#table-of-contents)

## 5. API

Contrato exato do enunciado. Todas as rotas devolvem `{pedido_id, situacao, pendencia, pedido, acessos}` (menos `/trilha`).

- `POST /pedidos` → 201. `POST /pedidos/{id}/respostas` → 200, 404, 409 (pendência inexistente ou já respondida), 422 (corpo inválido). `GET /pedidos/{id}` → 200/404. `GET /pedidos/{id}/trilha` → 200/404.
- Pendência `dado_faltante`: `{id, tipo, mensagem}`. Pendência `aprovacao`: `{id, tipo, mensagem, gestor: {nome, email}, acessos_sensiveis: ["github:infraestrutura", ...]}`.
- `pendencia.id` é o `interrupt_id` do `RequestInput`; a resposta é enviada ao `Runner` como `FunctionResponse(name="adk_request_input", id=pendencia_id)`, que identifica a invocação pausada.

[Back to Table of Contents](#table-of-contents)

## 6. Data Model

SQLite em `var/` (fora do Git):

- `var/esteira-sessoes.db`: sessões e eventos do ADK (`SqliteSessionService`). É o que permite retomar o workflow após reinício.
- `var/esteira.db`: tabelas `pedidos(pedido_id, situacao, pendencia, pedido, acessos, atualizado_em)` e `trilha(id, pedido_id, horario, etapa, detalhe)`.

Sem migrações: as tabelas são criadas com `CREATE TABLE IF NOT EXISTS` ao iniciar.

[Back to Table of Contents](#table-of-contents)

## 7. Audit Trail

Etapas: `pedido_recebido`, `pedido_estruturado`, `pergunta_rh`, `resposta_rh`, `politica_aplicada`, `aprovacao_solicitada`, `decisao_gestor`, `chamada_sistema` (método, URL, status, resultado, tentativa), `no_concluido`, `pedido_concluido`/`pedido_falhou`.

- O `AuditoriaPlugin` (`on_event_callback`, `on_user_message_callback`) registra perguntas, respostas e saídas de nós.
- A saída do agente não chega ao plugin como saída de nó (o Runner limpa `event.output` quando `message_as_output`), por isso `validar` grava `pedido_estruturado` diretamente.
- Cada chamada HTTP é registrada pelo cliente dos sistemas.

[Back to Table of Contents](#table-of-contents)

## 8. Configuration

`.env` (fora do Git), com `.env.example` versionado: `GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI=FALSE`, `ESTEIRA_MODELO`, `NIMBUS_SISTEMAS_URL`, `NIMBUS_DIRETORIO_URL`.

[Back to Table of Contents](#table-of-contents)

## 9. Risks and Framework Limitations

- Saída do agente invisível ao plugin → gravação explícita em `validar`.
- Contador de retentativas do `RetryConfig` não persiste entre retomadas → irrelevante, o reinício só é testado durante a espera humana.
- Modelos menores trocam cargo/nível ou devolvem vazio → `validar` confere tudo no MCP e reexecuta o agente (rota `reinterpretar`) até 3 vezes; o `LlmAgent` tem `RetryConfig` para erros de API.

[Back to Table of Contents](#table-of-contents)
