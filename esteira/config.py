"""Configuração da esteira. Único módulo que lê variáveis de ambiente."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

CAMINHO_POLITICA = RAIZ / "dados" / "politica.json"
PASTA_VAR = RAIZ / "var"
BANCO_ESTEIRA = PASTA_VAR / "esteira.db"
BANCO_SESSOES = PASTA_VAR / "esteira-sessoes.db"

MODELO = os.environ.get("ESTEIRA_MODELO", "gemini-2.5-flash")
SISTEMAS_URL = os.environ.get("NIMBUS_SISTEMAS_URL", "http://localhost:8100").rstrip("/")
DIRETORIO_URL = os.environ.get("NIMBUS_DIRETORIO_URL", "http://localhost:8765/mcp")
API_HOST = os.environ.get("ESTEIRA_HOST", "127.0.0.1")
API_PORTA = int(os.environ.get("ESTEIRA_PORTA", "8000"))

DOMINIO_EMAIL = "nimbus.dev"
NOME_APP = "esteira_de_acessos"
USUARIO_RH = "rh"
