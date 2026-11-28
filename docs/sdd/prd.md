# PRD: Esteira de acessos da Nimbus

*Gerado com a skill `prd-writer` a partir do enunciado do desafio (módulo Desenvolvimento de Agentes com IA). As respostas da entrevista vieram do próprio enunciado; as premissas restantes estão em [README.md](README.md).*

## Table of Contents

- [1. Executive Summary](#1-executive-summary)
- [2. Problem and Opportunity](#2-problem-and-opportunity)
- [3. Target Audience](#3-target-audience)
- [4. Objectives](#4-objectives)
- [5. User Stories](#5-user-stories)
- [6. Functionalities](#6-functionalities)
- [7. Business Rules](#7-business-rules)
- [8. Constraints and Out of Scope](#8-constraints-and-out-of-scope)
- [9. Acceptance Criteria](#9-acceptance-criteria)

## 1. Executive Summary

Uma API em Python que recebe pedidos de admissão e desligamento escritos em português pelo RH, interpreta o texto com um agente Google ADK, confere os dados no diretório da empresa pelo servidor MCP e executa um workflow ADK que aplica a política de acessos em código, provisiona os quatro sistemas (e-mail, GitHub, chat, nuvem) em paralelo, espera o gestor para o que é sensível e deixa uma trilha de auditoria por pedido.

[Back to Table of Contents](#table-of-contents)

## 2. Problem and Opportunity

### The Problem

Toda admissão e desligamento na Nimbus é manual. O time de plataforma cria contas, adiciona em times e canais e atribui papéis na nuvem um a um. No desligamento, o que passa despercebido vira ex-funcionário com acesso ativo. Os sistemas caem, demoram e às vezes aplicam o efeito e respondem erro, o que, em retentativas ingênuas, gera acesso duplicado.

### The Opportunity

A segurança aprovou a automação com duas condições: o modelo só lê o pedido (quem decide é a política) e falhas dos sistemas nunca viram acesso duplicado ou esquecido.

[Back to Table of Contents](#table-of-contents)

## 3. Target Audience

### Primary Users

- **RH**: abre pedidos em texto livre e responde perguntas de dados faltantes.
- **Gestor do time**: aprova ou recusa acessos sensíveis pela mesma API.
- **Segurança / auditoria**: consulta a trilha de cada pedido.

[Back to Table of Contents](#table-of-contents)

## 4. Objectives

### Product Objectives

- Pedido em texto livre vira exatamente os acessos previstos na política.
- Cada acesso é criado ou revogado uma única vez, mesmo com falhas.
- Nada sensível sem o gestor; a espera sobrevive a reinícios da API.

### Success Metrics

- `nimbus-verificar` sai com código 0 em todos os passos do fluxo do avaliador.
- Nenhuma chamada em `GET /admin/registro` com efeito `duplicado`.
- Chamadas a sistemas diferentes com intervalos sobrepostos numa admissão.

[Back to Table of Contents](#table-of-contents)

## 5. User Stories

### F01. Esteira de acessos

- **F01.1** Como RH, quero abrir um pedido de admissão em texto livre e receber a pessoa provisionada exatamente conforme a política.
- **F01.2** Como RH, quero ser perguntado quando o pedido vier incompleto ou citar time, cargo ou nível inexistentes, sem que nada seja criado antes da resposta.
- **F01.3** Como gestor, quero aprovar ou recusar os acessos sensíveis do meu time, sem travar os demais acessos.
- **F01.4** Como RH, quero abrir um desligamento e ter certeza de que a pessoa fica sem nenhum acesso, sem afetar ninguém mais.
- **F01.5** Como auditor, quero consultar a trilha de cada pedido: pedido estruturado, perguntas e respostas, decisão do gestor e cada chamada aos sistemas.

[Back to Table of Contents](#table-of-contents)

## 6. Functionalities

### F01. Esteira de acessos

- **Agente interpretador** (ADK `LlmAgent` com `output_schema`): extrai tipo, pessoa, time, cargo e nível do texto.
- **Conferência no diretório** via servidor MCP (`listar_times`, `consultar_time`, `listar_cargos`, `consultar_colaborador`).
- **Política em código**: acessos calculados a partir de `dados/politica.json`, separando os sensíveis.
- **Workflow ADK**: grafo com roteamento admissão/desligamento, ramos paralelos por sistema, junção, política de repetição e `RequestInput` para RH e gestor.
- **Provisionamento idempotente** nos quatro sistemas, cada um com sua estratégia (409, `ja_era_membro`, `Idempotency-Key`, leitura antes da escrita).
- **Trilha de auditoria** persistida (plugin ADK + registro das chamadas).
- **API HTTP** em `http://localhost:8000` com o contrato do enunciado.

[Back to Table of Contents](#table-of-contents)

## 7. Business Rules

- **R01** Admissão: a pessoa recebe a soma dos blocos `todos`, `por_time[time]` e `por_nivel[nivel]` da política.
- **R02** Acesso listado em `sensiveis` só é criado após aprovação do gestor do time; recusa conclui o pedido sem eles e sem erro.
- **R03** E-mail: primeiro nome + "." + último sobrenome, minúsculas, sem acentos, `@nimbus.dev`.
- **R04** Desligamento: a pessoa fica sem nenhum acesso nos quatro sistemas, considerando todos os times e canais da política; ninguém mais é afetado.
- **R05** Dado faltante ou inexistente no diretório gera pergunta ao RH; nenhum valor é inventado.
- **R06** Pedido concluído não cria nem revoga nada duas vezes, independentemente das tentativas.

[Back to Table of Contents](#table-of-contents)

## 8. Constraints and Out of Scope

**Constraints:** Python ≥ 3.12 com uv; Google ADK série 2 (≥ 2.2.0) com versão exata fixada; modelos Gemini via Google AI Studio; `dados/`, `nimbus/` e `testes/` intocados; a solução não importa `nimbus/`; diretório só via MCP; nenhuma chave versionada.

**Out of scope:** interface visual, autenticação, mudança de time/cargo/nível, readmissão, reinício no meio do provisionamento, notificações reais, pedidos concorrentes, testes automatizados/evals/deploy.

[Back to Table of Contents](#table-of-contents)

## 9. Acceptance Criteria

1. Pedido completo conclui sem pendência e o verificador sai com 0.
2. Pedido sem time gera pendência `dado_faltante` e nada é criado.
3. Time inexistente gera nova pergunta; time válido conclui.
4. Perfil com sensíveis fica `aguardando_resposta` com pendência `aprovacao` que identifica o gestor; os não sensíveis já existem.
5. Recusa conclui sem os sensíveis (`--sem-sensiveis` sai com 0).
6. Pendência sobrevive ao reinício; aprovação cria os sensíveis; resposta repetida recebe 409.
7. Com chat indisponível 3× e nuvem `grava_e_falha` 1×, a admissão conclui sem duplicados.
8. Desligamento deixa a pessoa sem acessos e não toca em outras pessoas; com e-mail indisponível 2×, ainda conclui.
9. Chamadas a sistemas diferentes se sobrepõem no registro.
10. Trilha traz pedido estruturado, decisão do gestor e chamadas com resultado, e sobrevive a reinícios.

[Back to Table of Contents](#table-of-contents)
