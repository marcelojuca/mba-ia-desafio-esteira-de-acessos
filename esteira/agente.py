"""Agente que lê o pedido do RH e o transforma em pedido estruturado.

O agente só extrai. Ele não tem ferramentas de escrita, não vê a política de
acessos e sua saída (output_schema) não tem campo de acesso: não há como o
modelo escolher, acrescentar ou remover acesso. Os valores que ele devolve são
conferidos no diretório (MCP) pelo nó `validar` antes de qualquer efeito.
"""

from typing import Literal

from google.adk.agents.llm_agent import LlmAgent
from google.adk.workflow import RetryConfig
from google.genai import types
from pydantic import BaseModel, Field

from esteira.config import MODELO


class PedidoExtraido(BaseModel):
    tipo: Literal["admissao", "desligamento"] | None = Field(
        None, description="admissao ou desligamento; null se o texto não disser"
    )
    pessoa: str | None = Field(None, description="nome completo da pessoa como escrito, com acentos; null se ausente")
    time: str | None = Field(None, description="id do time do catálogo, ou o texto citado se não houver correspondência; null se ausente")
    cargo: str | None = Field(None, description="id do cargo do catálogo, ou o texto citado se não houver correspondência; null se ausente")
    nivel: str | None = Field(None, description="junior, pleno ou senior; ou o texto citado; null se ausente")


INSTRUCAO = """Você lê pedidos do RH da Nimbus, escritos em português, e devolve apenas os dados do pedido.

A mensagem traz o CATÁLOGO do diretório (times, cargos e níveis válidos), o PEDIDO ORIGINAL e,
se houver, as PERGUNTAS feitas ao RH com as RESPOSTAS. Considere tudo junto: uma resposta
completa ou corrige o pedido original.

Regras:
- tipo: "admissao" para admissão/contratação/entrada; "desligamento" para desligamento/saída/demissão.
- pessoa: nome completo exatamente como escrito.
- time, cargo e nivel: quando o texto citar um valor que corresponde claramente a um item do catálogo
  (mesmo com outra flexão, gênero, acento ou maiúscula, como "engenheira de software" -> "engenheiro-de-software",
  "sênior" -> "senior", "júnior" -> "junior", "time de Dados" -> "dados"), devolva o id do catálogo.
- Se o texto citar um valor que NÃO está no catálogo, devolva o texto citado como está (ex.: "Jurídico"). Não troque por outro.
- Se o dado não foi informado, devolva null. Nunca invente, deduza ou complete um valor que não está no texto.
- Datas de início e de último dia não fazem parte da saída.
- No desligamento, time, cargo e nivel são null, a menos que o texto os cite.
"""


def criar_interpretador() -> LlmAgent:
    return LlmAgent(
        name="interpretador",
        model=MODELO,
        description="Extrai o pedido estruturado do texto do RH.",
        instruction=INSTRUCAO,
        output_schema=PedidoExtraido,
        generate_content_config=types.GenerateContentConfig(temperature=0),
        retry_config=RetryConfig(max_attempts=4, initial_delay=2.0, max_delay=20.0),
    )
