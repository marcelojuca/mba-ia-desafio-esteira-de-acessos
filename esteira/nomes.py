"""Normalização de texto e geração determinística do e-mail corporativo."""

import re
import unicodedata

from esteira.config import DOMINIO_EMAIL


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos e sem espaços nas pontas."""
    decomposto = unicodedata.normalize("NFKD", texto.strip().casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def como_id(texto: str) -> str:
    """'Analista de Produto' -> 'analista-de-produto'."""
    return re.sub(r"[^a-z0-9]+", "-", normalizar(texto)).strip("-")


def partes_do_nome(nome: str) -> list[str]:
    return [p for p in re.split(r"\s+", nome.strip()) if p]


def gerar_email(nome: str) -> str:
    """Primeiro nome + último sobrenome, minúsculas, sem acentos, @nimbus.dev (regra R03)."""
    partes = partes_do_nome(nome)
    if len(partes) < 2:
        raise ValueError(f"nome completo exige nome e sobrenome, recebido: {nome!r}")
    primeiro = re.sub(r"[^a-z0-9]", "", normalizar(partes[0]))
    ultimo = re.sub(r"[^a-z0-9]", "", normalizar(partes[-1]))
    return f"{primeiro}.{ultimo}@{DOMINIO_EMAIL}"
