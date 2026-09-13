"""Autenticação contra o Active Directory da Arqplast.

Porta em Python da mesma estratégia usada no projeto arq-finance
(`hub-finance/backend/src/integrations/ad/ad.provider.ts`): o AD rejeita
busca anônima/por conta de serviço, então o bind já é feito com as
credenciais do próprio usuário (sem conta de serviço), e a busca por
displayName/mail acontece autenticada como esse mesmo usuário.
"""
import logging
from typing import Optional, TypedDict

from ldap3 import Connection, SUBTREE, Server
from ldap3.utils.conv import escape_filter_chars

from . import config

logger = logging.getLogger("arq_rsia.ad_auth")


class AdUser(TypedDict):
    codigo: str
    nome: str
    email: str


def _ad_configurado() -> bool:
    return bool(config.AD_SERVERS and config.AD_DOMAIN and config.AD_BASE_DN)


def autenticar_no_ad(codigo: str, senha: str) -> Optional[AdUser]:
    if not _ad_configurado() or not codigo or not senha:
        return None

    servidores = [s.strip() for s in config.AD_SERVERS.split(",") if s.strip()]
    principal = f"{codigo}@{config.AD_DOMAIN}"
    filtro = f"(&(objectClass=user)(sAMAccountName={escape_filter_chars(codigo)}))"
    timeout_s = max(1, config.AD_CONNECT_TIMEOUT_MS // 1000)

    for host in servidores:
        try:
            server = Server(host, use_ssl=config.AD_USE_LDAPS, connect_timeout=timeout_s)
            conn = Connection(
                server,
                user=principal,
                password=senha,
                auto_bind=True,
                receive_timeout=timeout_s,
            )
            try:
                conn.search(
                    config.AD_BASE_DN,
                    filtro,
                    search_scope=SUBTREE,
                    attributes=["displayName", "mail", "cn"],
                )
                entry = conn.entries[0] if conn.entries else None
                nome = ""
                email = ""
                if entry is not None:
                    if "displayName" in entry and entry.displayName.value:
                        nome = str(entry.displayName.value)
                    elif "cn" in entry and entry.cn.value:
                        nome = str(entry.cn.value)
                    if "mail" in entry and entry.mail.value:
                        email = str(entry.mail.value)
                return AdUser(codigo=codigo.lower(), nome=(nome or codigo).strip(), email=email.strip())
            finally:
                conn.unbind()
        except Exception as err:
            # Qualquer falha de bind/rede com este controlador (credenciais
            # inválidas, host inalcançável, timeout etc.) — tenta o próximo.
            logger.warning("ad_bind_falhou host=%s erro=%s", host, err)
            continue

    return None
