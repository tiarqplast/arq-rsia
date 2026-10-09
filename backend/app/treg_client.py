"""Cliente mínimo do treg.to — usado pela Talent IAAP para buscar
profissionais em bases externas (app/talent_fontes.py).

O treg encaminha `POST /call/<endpoint>` ao provedor (Exa, Icypeas...) com a
chave dele e devolve a resposta do provedor sem alteração. O custo cobrado
vem no header `X-Treg-Cost-Micro` (micro-dólares) e o `X-Treg-Call-Id`
identifica a chamada para conferência no painel do treg.

Proteções de gasto:
- `X-Treg-Route-Max-Cost`: teto por chamada (TREG_CUSTO_MAXIMO_USD); acima
  dele o treg responde 402 em vez de cobrar;
- `Idempotency-Key`: derivada do endpoint + corpo, então repetir a mesma
  busca (ou uma nova tentativa após falha de rede) não é cobrada duas vezes.
"""
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Optional

import httpx

from . import config

logger = logging.getLogger(__name__)


class TregError(Exception):
    def __init__(self, mensagem: str, status: int | None = None, detalhe: str | None = None,
                 tentar_em_segundos: int | None = None, codigo: str | None = None):
        super().__init__(mensagem)
        self.status = status
        self.detalhe = detalhe
        self.tentar_em_segundos = tentar_em_segundos
        # Ex.: "route_max_cost" — todos os provedores restantes custam mais
        # que o teto por chamada (não é falta de saldo).
        self.codigo = codigo


@dataclass
class RespostaTreg:
    endpoint: str
    dados: dict
    custo_micro: int
    call_id: Optional[str]

    @property
    def custo_usd(self) -> float:
        return self.custo_micro / 1_000_000


def credenciais_configuradas() -> bool:
    return bool(config.TREG_TOKEN)


def _cliente_http() -> httpx.Client:
    return httpx.Client(timeout=config.TREG_TIMEOUT_SECONDS)


def chave_idempotencia(endpoint: str, corpo: dict) -> str:
    conteudo = json.dumps([endpoint, corpo], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(conteudo.encode("utf-8")).hexdigest()


def _inteiro(valor: Optional[str]) -> Optional[int]:
    try:
        return int(valor) if valor is not None else None
    except ValueError:
        return None


def _codigo_erro(resposta: httpx.Response) -> Optional[str]:
    try:
        detalhe = resposta.json().get("detail")
    except (ValueError, AttributeError):
        return None
    return detalhe.get("error") if isinstance(detalhe, dict) else None


def _erro(resposta: httpx.Response, endpoint: str) -> TregError:
    status, corpo = resposta.status_code, resposta.text[:500]
    codigo = _codigo_erro(resposta)
    if status in (401, 403):
        mensagem = "Token do treg inválido ou sem acesso. Verifique TREG_TOKEN/TREG_ORG no backend/.env."
    elif status == 402 and codigo == "route_max_cost":
        mensagem = ("Os provedores disponíveis para esta consulta custam mais que o teto por chamada "
                    f"(US$ {config.TREG_CUSTO_MAXIMO_USD:.2f}, TREG_CUSTO_MAXIMO_USD).")
    elif status == 402:
        mensagem = ("Saldo do treg insuficiente ou custo acima do teto por chamada "
                    "(TREG_CUSTO_MAXIMO_USD). Recarregue a conta em treg.to.")
    elif status in (429, 503):
        mensagem = "O provedor de busca está sobrecarregado no momento. Tente novamente em instantes."
    elif status == 404:
        mensagem = f"Endpoint {endpoint} não encontrado no catálogo do treg."
    else:
        mensagem = f"O treg retornou erro {status} ao chamar {endpoint}."
    return TregError(mensagem, status, corpo, _inteiro(resposta.headers.get("Retry-After")), codigo)


def chamar(endpoint: str, corpo: dict, custo_maximo_usd: Optional[float] = None) -> RespostaTreg:
    """POST em `/call/<endpoint>` com `corpo` JSON. Erros HTTP e respostas
    que não são JSON viram TregError com mensagem para o recrutador."""
    if not credenciais_configuradas():
        raise TregError("Talent IAAP desligada: configure TREG_TOKEN no backend/.env.")
    teto = config.TREG_CUSTO_MAXIMO_USD if custo_maximo_usd is None else custo_maximo_usd
    headers = {
        "X-Treg-Token": config.TREG_TOKEN,
        "X-Treg-Route-Max-Cost": f"{teto:.4f}",
        "Idempotency-Key": chave_idempotencia(endpoint, corpo),
    }
    if config.TREG_ORG:
        headers["X-Treg-Org"] = config.TREG_ORG
    with _cliente_http() as cliente:
        try:
            resposta = cliente.post(f"{config.TREG_BASE_URL}/call/{endpoint}", json=corpo, headers=headers)
        except httpx.TimeoutException as erro:
            raise TregError(f"Tempo esgotado aguardando o treg ({endpoint}).") from erro
        except httpx.HTTPError as erro:
            raise TregError(f"Falha ao conectar ao treg: {erro}") from erro
    custo_micro = _inteiro(resposta.headers.get("X-Treg-Cost-Micro")) or 0
    call_id = resposta.headers.get("X-Treg-Call-Id")
    logger.info("treg %s -> HTTP %s, custo %s micro-USD, call_id %s",
                endpoint, resposta.status_code, custo_micro, call_id)
    if resposta.status_code >= 400:
        raise _erro(resposta, endpoint)
    try:
        dados = resposta.json()
    except ValueError as erro:
        raise TregError(f"Resposta inválida do treg ao chamar {endpoint}.", resposta.status_code,
                        resposta.text[:500]) from erro
    if not isinstance(dados, dict):
        raise TregError(f"Resposta inesperada do treg ao chamar {endpoint}.", resposta.status_code)
    return RespostaTreg(endpoint=endpoint, dados=dados, custo_micro=custo_micro, call_id=call_id)
