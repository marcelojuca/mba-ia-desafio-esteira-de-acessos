"""Política de acessos aplicada em código (Garantia 1).

A lista de acessos de cada pessoa sai exclusivamente de `dados/politica.json`,
a partir do time e do nível já conferidos no diretório. O modelo não participa
deste cálculo: ele nunca vê a política e sua saída não contém acessos.
"""

import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

from esteira.config import CAMINHO_POLITICA

BLOCOS = ("todos", "por_time", "por_nivel")
CHAVES = ("times_github", "canais", "papeis_nuvem")


@dataclass
class Acessos:
    """Acessos de uma pessoa, um campo por sistema."""

    email: bool = False
    times_github: list[str] = field(default_factory=list)
    canais: list[str] = field(default_factory=list)
    papeis_nuvem: list[str] = field(default_factory=list)

    def para_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def de_dict(cls, dados: dict[str, Any]) -> "Acessos":
        return cls(**{k: dados.get(k, v) for k, v in asdict(cls()).items()})

    def vazio(self) -> bool:
        return not (self.email or self.times_github or self.canais or self.papeis_nuvem)

    def rotulos(self, email: str) -> list[str]:
        """Identificadores 'sistema:recurso' usados na API e na trilha."""
        rotulos = [f"email:{email}"] if self.email else []
        rotulos += [f"github:{t}" for t in self.times_github]
        rotulos += [f"chat:{c}" for c in self.canais]
        rotulos += [f"nuvem:{p}" for p in self.papeis_nuvem]
        return rotulos


@lru_cache(maxsize=1)
def carregar_politica() -> dict[str, Any]:
    with CAMINHO_POLITICA.open(encoding="utf-8") as arquivo:
        return json.load(arquivo)


def _sem_repetir(itens: list[str]) -> list[str]:
    return list(dict.fromkeys(itens))


def calcular_acessos(time: str, nivel: str) -> tuple[Acessos, Acessos]:
    """Soma `todos` + `por_time[time]` + `por_nivel[nivel]` e separa os sensíveis.

    Devolve (nao_sensiveis, sensiveis). A união dos dois é exatamente o que a
    política dá para o time e o nível.
    """
    politica = carregar_politica()
    if time not in politica["por_time"]:
        raise ValueError(f"time fora da política: {time!r}; esperado um de {sorted(politica['por_time'])}")
    if nivel not in politica["por_nivel"]:
        raise ValueError(f"nível fora da política: {nivel!r}; esperado um de {sorted(politica['por_nivel'])}")
    camadas = (politica["todos"], politica["por_time"][time], politica["por_nivel"][nivel])
    marcados = politica.get("sensiveis", {})
    comuns, sensiveis = Acessos(), Acessos()
    comuns.email = any(c.get("email", False) for c in camadas)
    for chave in CHAVES:
        todos_itens = _sem_repetir([item for c in camadas for item in c.get(chave, [])])
        setattr(comuns, chave, [i for i in todos_itens if i not in marcados.get(chave, [])])
        setattr(sensiveis, chave, [i for i in todos_itens if i in marcados.get(chave, [])])
    return comuns, sensiveis


def universo_de_recursos() -> Acessos:
    """Todos os times, canais e papéis que aparecem em qualquer bloco da política.

    Usado no desligamento (Garantia 5): a revogação varre esse universo inteiro,
    inclusive os sensíveis, sem depender do time atual da pessoa.
    """
    politica = carregar_politica()
    blocos = [politica["todos"], *politica["por_time"].values(), *politica["por_nivel"].values()]
    blocos.append(politica.get("sensiveis", {}))
    universo = Acessos(email=True)
    for chave in CHAVES:
        setattr(universo, chave, _sem_repetir([i for b in blocos for i in b.get(chave, [])]))
    return universo
