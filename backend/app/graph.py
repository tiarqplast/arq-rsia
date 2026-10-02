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


LIMITE_ENVIO_SIMPLES = 4 * 1024 * 1024
TAMANHO_PARTE = 320 * 1024 * 16  # 5 MB, múltiplo de 320 KiB como o Graph exige


def listar_tudo(caminho: str, params: dict | None = None, traduzir_erro=None) -> list[dict]:
    """Segue @odata.nextLink até o fim e devolve todos os itens de `value`."""
    itens, proximo, parametros = [], caminho, params
    while proximo:
        resposta = requisicao("GET", proximo, params=parametros, traduzir_erro=traduzir_erro) or {}
        itens.extend(resposta.get("value", []))
        link = resposta.get("@odata.nextLink")
        proximo = link[len(GRAPH_BASE):] if link and link.startswith(GRAPH_BASE) else None
        parametros = None  # o nextLink já traz os parâmetros
    return itens


def enviar_arquivo(caminho_item: str, conteudo: bytes, traduzir_erro=None) -> dict:
    """Grava `conteudo` no item do OneDrive/SharePoint endereçado por
    `caminho_item` (ex.: "/drives/{d}/items/{pasta}:/nome.pdf:"), substituindo
    se já existir. Até 4 MB vai numa requisição; acima, por sessão de envio."""
    token = _obter_token()
    if len(conteudo) <= LIMITE_ENVIO_SIMPLES:
        with _cliente_http() as cliente:
            try:
                resposta = cliente.put(
                    f"{GRAPH_BASE}{caminho_item}/content", content=conteudo,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream"},
                )
            except httpx.HTTPError as erro:
                raise GraphError(f"Falha ao conectar ao Microsoft Graph: {erro}") from erro
        if resposta.status_code >= 400:
            raise GraphError((traduzir_erro or _mensagem_padrao)(resposta.status_code, resposta.text),
                             resposta.status_code, resposta.text[:500])
        return resposta.json()

    sessao = requisicao("POST", f"{caminho_item}/createUploadSession",
                        {"item": {"@microsoft.graph.conflictBehavior": "replace"}}, traduzir_erro=traduzir_erro) or {}
    url = sessao.get("uploadUrl")
    if not url:
        raise GraphError("O Microsoft Graph não abriu a sessão de envio do arquivo.")
    total, resposta = len(conteudo), None
    with httpx.Client(timeout=120) as cliente:  # a URL da sessão já é autenticada
        for inicio in range(0, total, TAMANHO_PARTE):
            parte = conteudo[inicio:inicio + TAMANHO_PARTE]
            fim = inicio + len(parte) - 1
            try:
                resposta = cliente.put(url, content=parte, headers={"Content-Range": f"bytes {inicio}-{fim}/{total}"})
            except httpx.HTTPError as erro:
                raise GraphError(f"Falha ao enviar parte do arquivo ao Microsoft Graph: {erro}") from erro
            if resposta.status_code >= 400:
                raise GraphError((traduzir_erro or _mensagem_padrao)(resposta.status_code, resposta.text),
                                 resposta.status_code, resposta.text[:500])
    return resposta.json() if resposta is not None and resposta.content else {}
