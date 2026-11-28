# Esteira de acessos da Nimbus

## Run, check, migrate
- Install: `cp .env.example .env` (preencher `GOOGLE_API_KEY`) e `uv sync`.
- Start (três terminais, a partir da raiz): `uv run nimbus-sistemas`, `uv run nimbus-diretorio`, `uv run esteira-api`.
- Stop: Ctrl+C em cada terminal.
- Gates: `uv sync`, `uv run pytest`, `uv run python -c "import esteira.api"`.
- Migrations: nenhuma; as tabelas SQLite em `var/` são criadas ao iniciar.

## Rules
- Nunca altere `dados/`, `nimbus/` ou `testes/` e nunca importe `nimbus` a partir de `esteira/`.
- O diretório é consultado só pelo MCP (`esteira/diretorio.py`).
- Acessos saem só de `esteira/politica.py`; o modelo apenas extrai o pedido.
- Toda escrita nos sistemas lê o estado antes (`esteira/sistemas.py`).

## SDD Settings
| Setting | Value |
|---|---|
| `SDD_ROOT` | `docs/sdd/` |
| `TRACKER` | `none` |
| `DOC_RULES` | documentação em português; contrato guiado pelo fluxo do avaliador do enunciado |
