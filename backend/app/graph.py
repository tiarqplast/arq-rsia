"""Cliente mínimo do Microsoft Graph (autenticação de aplicação).

Compartilhado pela Agenda de Entrevistas (app/outlook_agenda.py) e pela
importação de currículos por e-mail (app/email_curriculos.py). Usa o App
Registration das variáveis GRAPH_* com client credentials; cada integração
exige a sua permissão de aplicação (Calendars.ReadWrite, Mail.ReadWrite).
"""
import json
import threading
import time
from typing import Callable, Optional

import httpx

from . import config

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphError(Exception):
    def __init__(self, mensagem: str, status: int | None = None, detalhe: str | None = None):
        super().__init__(mensagem)
        self.status = status
        self.detalhe = detalhe


def credenciais_configuradas() -> bool:
    return bool(config.GRAPH_TENANT_ID and config.GRAPH_CLIENT_ID and config.GRAPH_CLIENT_SECRET)


_token_lock = threading.Lock()
_token_cache: dict = {"valor": None, "expira_em": 0.0}


def _cliente_http() -> httpx.Client:
    return httpx.Client(timeout=30)


def _obter_token() -> str:
    with _token_lock:
        if _token_cache["valor"] and time.monotonic() < _token_cache["expira_em"]:
            return _token_cache["valor"]
        with _cliente_http() as cliente:
            try:
                resposta = cliente.post(
                    f"https://login.microsoftonline.com/{config.GRAPH_TENANT_ID}/oauth2/v2.0/token",
                    data={
                        "client_id": config.GRAPH_CLIENT_ID,
                        "client_secret": config.GRAPH_CLIENT_SECRET,
                        "scope": "https://graph.microsoft.com/.default",
                        "grant_type": "client_credentials",
                    },
                )
            except httpx.HTTPError as erro:
                raise GraphError(f"Falha ao conectar ao Microsoft Graph: {erro}") from erro
        if resposta.status_code != 200:
            raise GraphError(
                f"Falha ao autenticar no Microsoft Graph (HTTP {resposta.status_code}). Verifique as credenciais GRAPH_*.",
                resposta.status_code, resposta.text[:500],
            )
        corpo = resposta.json()
        token = corpo.get("access_token")
        if not token:
            raise GraphError("Microsoft Graph não retornou access_token.")
        # Renova um minuto antes do vencimento informado.
        _token_cache["valor"] = token
        _token_cache["expira_em"] = time.monotonic() + max(int(corpo.get("expires_in", 3600)) - 60, 60)
        return token


def codigo_e_mensagem(corpo: str) -> tuple[str, str]:
    try:
        erro = json.loads(corpo).get("error", {})
        return erro.get("code", ""), erro.get("message", "")
    except (ValueError, AttributeError):
        return "", corpo[:200]


def _mensagem_padrao(status: int, corpo: str) -> str:
    codigo, mensagem = codigo_e_mensagem(corpo)
    return f"Microsoft Graph retornou erro {status}: {codigo} {mensagem}".strip()


def requisicao(
    metodo: str,
    caminho: str,
    corpo: dict | None = None,
    params: dict | None = None,
    traduzir_erro: Optional[Callable[[int, str], str]] = None,
) -> dict | None:
    """Chama `GRAPH_BASE + caminho`. Erros HTTP viram GraphError com a
    mensagem de `traduzir_erro` (específica de cada integração)."""
    token = _obter_token()
    with _cliente_http() as cliente:
        try:
            resposta = cliente.request(
                metodo, f"{GRAPH_BASE}{caminho}", json=corpo, params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as erro:
            raise GraphError(f"Falha ao conectar ao Microsoft Graph: {erro}") from erro
    if resposta.status_code >= 400:
        raise GraphError(
            (traduzir_erro or _mensagem_padrao)(resposta.status_code, resposta.text),
            resposta.status_code, resposta.text[:500],
        )
    if resposta.status_code == 204 or not resposta.content:
        return None
    return resposta.json()
