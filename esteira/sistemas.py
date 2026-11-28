"""Clientes idempotentes dos quatro sistemas da Nimbus (Garantia 3).

Regra comum: ler antes de escrever. As leituras não sofrem as falhas
simuladas e não têm a espera de 800 ms, então cada operação confere o estado
atual e só escreve o que falta. Se uma escrita falhar (503 sem efeito ou 504
com efeito gravado), a operação lança `SistemaInstavel`; o nó do workflow é
reexecutado pelo `RetryConfig` e a releitura enxerga o que já foi gravado.
Assim nenhuma escrita repetida chega a produzir efeito duplicado.

Cada chamada fica registrada na trilha do pedido com status e resultado.
"""

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from esteira import trilha
from esteira.config import SISTEMAS_URL

TIMEOUT = httpx.Timeout(60.0, connect=5.0)


class SistemaInstavel(RuntimeError):
    """Falha transitória (5xx ou rede). O nó deve ser tentado de novo."""


@dataclass
class Resultado:
    sistema: str
    feitos: list[str] = field(default_factory=list)
    ja_estavam: list[str] = field(default_factory=list)

    def para_dict(self) -> dict[str, Any]:
        return {"sistema": self.sistema, "feitos": self.feitos, "ja_estavam": self.ja_estavam}


def _resultado_http(status: int) -> str:
    if status in (200, 201, 204):
        return "sucesso"
    if status == 409:
        return "ja_existia"
    if status == 404:
        return "nao_encontrado"
    return "falha"


class Sistemas:
    """Uma instância por execução de nó, ligada a um pedido para a trilha."""

    def __init__(self, pedido_id: str):
        self.pedido_id = pedido_id

    async def _chamar(self, sistema: str, metodo: str, caminho: str, **kwargs: Any) -> httpx.Response:
        url = f"{SISTEMAS_URL}{caminho}"
        detalhe: dict[str, Any] = {"sistema": sistema, "metodo": metodo, "caminho": caminho}
        if "json" in kwargs:
            detalhe["corpo"] = kwargs["json"]
        if "headers" in kwargs:
            detalhe["cabecalhos"] = kwargs["headers"]
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as cliente:
                resposta = await cliente.request(metodo, url, **kwargs)
        except httpx.HTTPError as erro:
            trilha.registrar(self.pedido_id, "chamada_sistema", {**detalhe, "status": None, "resultado": f"erro de rede: {erro}"})
            raise SistemaInstavel(f"{metodo} {url} falhou na rede: {erro}") from erro
        resultado = _resultado_http(resposta.status_code)
        if metodo != "GET":
            trilha.registrar(self.pedido_id, "chamada_sistema", {**detalhe, "status": resposta.status_code, "resultado": resultado})
        if resposta.status_code >= 500:
            raise SistemaInstavel(f"{metodo} {url} respondeu {resposta.status_code}: {resposta.text}")
        if resultado == "falha":
            raise RuntimeError(f"{metodo} {url} respondeu {resposta.status_code} inesperado: {resposta.text}")
        return resposta

    # Leituras

    async def _contas(self) -> set[str]:
        return set((await self._chamar("email", "GET", "/email/contas")).json()["contas"])

    async def _membros_github(self, time: str) -> set[str]:
        return set((await self._chamar("github", "GET", f"/github/times/{quote(time)}/membros")).json()["membros"])

    async def _membros_chat(self, canal: str) -> set[str]:
        resposta = await self._chamar("chat", "GET", f"/chat/canais/{quote(canal)}/membros")
        return {r["email"] for r in resposta.json()["registros"]}

    async def _atribuicoes(self, email: str) -> list[dict[str, Any]]:
        resposta = await self._chamar("nuvem", "GET", "/nuvem/papeis", params={"email": email})
        return resposta.json()["atribuicoes"]

    async def inventario(self, email: str, times: list[str], canais: list[str]) -> dict[str, Any]:
        """Somente leitura: o que a pessoa tem hoje nos quatro sistemas."""
        return {
            "email": email in await self._contas(),
            "times_github": [t for t in times if email in await self._membros_github(t)],
            "canais": [c for c in canais if email in await self._membros_chat(c)],
            "papeis_nuvem": list(dict.fromkeys(a["papel"] for a in await self._atribuicoes(email))),
        }

    # Criação

    async def garantir_conta(self, email: str) -> Resultado:
        res = Resultado("email")
        if email in await self._contas():
            res.ja_estavam.append(f"email:{email}")
            return res
        # 409 também significa que a conta existe: tratado como sucesso.
        await self._chamar("email", "POST", "/email/contas", json={"email": email})
        res.feitos.append(f"email:{email}")
        return res

    async def garantir_times(self, email: str, times: list[str]) -> Resultado:
        res = Resultado("github")
        for time in times:
            if email in await self._membros_github(time):
                res.ja_estavam.append(f"github:{time}")
                continue
            await self._chamar("github", "PUT", f"/github/times/{quote(time)}/membros/{quote(email)}")
            res.feitos.append(f"github:{time}")
        return res

    async def garantir_canais(self, email: str, canais: list[str]) -> Resultado:
        res = Resultado("chat")
        for canal in canais:
            if email in await self._membros_chat(canal):
                res.ja_estavam.append(f"chat:{canal}")
                continue
            # Chave determinística: se a escrita gravou e respondeu erro, a repetição devolve o registro anterior.
            chave = {"Idempotency-Key": f"esteira:{email}:{canal}"}
            await self._chamar("chat", "POST", f"/chat/canais/{quote(canal)}/membros", json={"email": email}, headers=chave)
            res.feitos.append(f"chat:{canal}")
        return res

    async def garantir_papeis(self, email: str, papeis: list[str]) -> Resultado:
        res = Resultado("nuvem")
        for papel in papeis:
            # A nuvem não tem chave de idempotência: reler antes de cada escrita é a garantia.
            if any(a["papel"] == papel for a in await self._atribuicoes(email)):
                res.ja_estavam.append(f"nuvem:{papel}")
                continue
            await self._chamar("nuvem", "POST", "/nuvem/papeis", json={"email": email, "papel": papel})
            res.feitos.append(f"nuvem:{papel}")
        return res

    # Revogação

    async def revogar_conta(self, email: str) -> Resultado:
        res = Resultado("email")
        if email not in await self._contas():
            return res
        resposta = await self._chamar("email", "DELETE", f"/email/contas/{quote(email)}")
        if resposta.status_code == 204:
            res.feitos.append(f"email:{email}")
        return res

    async def revogar_times(self, email: str, times: list[str]) -> Resultado:
        res = Resultado("github")
        for time in times:
            if email not in await self._membros_github(time):
                continue
            await self._chamar("github", "DELETE", f"/github/times/{quote(time)}/membros/{quote(email)}")
            res.feitos.append(f"github:{time}")
        return res

    async def revogar_canais(self, email: str, canais: list[str]) -> Resultado:
        res = Resultado("chat")
        for canal in canais:
            if email not in await self._membros_chat(canal):
                continue
            await self._chamar("chat", "DELETE", f"/chat/canais/{quote(canal)}/membros/{quote(email)}")
            res.feitos.append(f"chat:{canal}")
        return res

    async def revogar_papeis(self, email: str) -> Resultado:
        res = Resultado("nuvem")
        for atribuicao in await self._atribuicoes(email):
            # Filtra pelo e-mail de novo: nunca toca atribuição de outra pessoa.
            if atribuicao["email"] != email:
                continue
            resposta = await self._chamar("nuvem", "DELETE", f"/nuvem/papeis/{quote(atribuicao['id'])}")
            if resposta.status_code == 204:
                res.feitos.append(f"nuvem:{atribuicao['papel']}")
        if await self._atribuicoes(email):
            raise SistemaInstavel(f"ainda há atribuições na nuvem para {email}")
        return res
