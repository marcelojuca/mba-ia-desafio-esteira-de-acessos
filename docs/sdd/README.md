# SDD: esteira de acessos

Fluxo seguido com as skills de `.claude/skills` (origem: `devfullcycle/mba-ia-videomax-harness-scaffold`):

1. `prd-writer` → [prd.md](prd.md)
2. `spec-writer` → [f01-esteira-de-acessos/spec.md](f01-esteira-de-acessos/spec.md), [plan.md](f01-esteira-de-acessos/plan.md), [contract.md](f01-esteira-de-acessos/contract.md)
3. `implement-feature` → um commit por fase do plano
4. `evaluator` → `f01-esteira-de-acessos/eval-report-<ts>.md`

## Premissas

| Premissa | Confiança |
|---|---|
| Uma única feature (F01) cobre o desafio; as cinco garantias são fases dela. | alta |
| As respostas da entrevista do PRD estão no enunciado; não houve entrevista ao vivo. | alta |
| `acessos.criados` lista os acessos garantidos pela esteira; `acessos.revogados`, o inventário encontrado antes da revogação. | média |
| Respostas a pendência fora do formato (`texto` ou `aprovado` booleano) recebem 422 e mantêm a pendência aberta. | média |
