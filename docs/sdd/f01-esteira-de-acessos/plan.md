# Implementation Plan: F01 Esteira de acessos

## Table of Contents

- [Prerequisites](#prerequisites)
- [Phase 1: Determinismo e integrações](#phase-1-determinismo-e-integrações)
- [Phase 2: Agente e workflow](#phase-2-agente-e-workflow)
- [Phase 3: API, trilha e persistência](#phase-3-api-trilha-e-persistência)
- [Phase 4: Documentação e avaliação](#phase-4-documentação-e-avaliação)

## Prerequisites

Repo: mba-ia-desafio-esteira-de-acessos

- Ler [spec.md](spec.md) e [contract.md](contract.md).
- `uv sync`; subir `uv run nimbus-sistemas` e `uv run nimbus-diretorio` a partir da raiz.
- Não alterar `dados/`, `nimbus/`, `testes/`; não importar `nimbus`.

[Back to Table of Contents](#table-of-contents)

## Phase 1: Determinismo e integrações

Repo: mba-ia-desafio-esteira-de-acessos

**1. Dependências** — fixar `google-adk==2.2.0` no `pyproject.toml`, adicionar o pacote `esteira` ao build e o script `esteira-api`.

**2. Configuração** — `esteira/config.py` com `.env` e valores padrão; `.env.example` sem segredos.

**3. Política e e-mail** — `esteira/politica.py` (soma dos três blocos, separação dos sensíveis, universo de recursos para revogação) e `esteira/nomes.py`.

**4. Diretório MCP** — `esteira/diretorio.py` com cliente streamable HTTP para as quatro ferramentas.

**5. Sistemas** — `esteira/sistemas.py` com leitura-antes-da-escrita por sistema, `Idempotency-Key` no chat e exceção `SistemaInstavel` para 5xx/rede.

[Back to Table of Contents](#table-of-contents)

## Phase 2: Agente e workflow

Repo: mba-ia-desafio-esteira-de-acessos

**6. Agente** — `esteira/agente.py`: `LlmAgent` `single_turn` com `output_schema` e instrução que proíbe inventar valores.

**7. Grafo** — `esteira/workflow.py`: nós de código, rotas, ciclo de perguntas ao RH, ramos paralelos com `RetryConfig`, `JoinNode`s e o ramo de aprovação com `RequestInput`.

[Back to Table of Contents](#table-of-contents)

## Phase 3: API, trilha e persistência

Repo: mba-ia-desafio-esteira-de-acessos

**8. Trilha e pedidos** — `esteira/trilha.py`, `esteira/pedidos.py` em SQLite sob `var/`.

**9. Plugin** — `esteira/plugin.py` registrando perguntas, respostas e saídas de nós.

**10. Serviço e API** — `esteira/servico.py` (Runner + `SqliteSessionService`, pausa/retomada por `FunctionResponse`) e `esteira/api.py` com o contrato.

[Back to Table of Contents](#table-of-contents)

## Phase 4: Documentação e avaliação

Repo: mba-ia-desafio-esteira-de-acessos

**11. README** — seções Arquitetura, Garantias (arquivo e trecho de cada garantia) e Como rodar.

**12. Avaliação** — exercitar cada item do [contract.md](contract.md) com o fluxo do avaliador e registrar `eval-report-<ts>.md`.

[Back to Table of Contents](#table-of-contents)
