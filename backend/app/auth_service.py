"""Login local (bcrypt) sempre tentado primeiro; Active Directory é o
fallback — mesma ordem usada no projeto arq-finance. Isso preserva contas
locais (ex.: a conta inicial gerada em `seed.py`) e ainda dá acesso
automático a qualquer conta de domínio válida.

`identificador` aceita e-mail (contas locais) OU o login curto do AD
(sAMAccountName, ex.: "alisson.santos" — com ou sem "@dominio").
"""
import logging
from typing import Optional

from sqlalchemy.orm import Session

from .ad_auth import autenticar_no_ad
from .models import Recrutador
from .security import verificar_senha

logger = logging.getLogger("arq_rsia.auth")


def buscar_por_email_ou_login(db: Session, identificador: str) -> Optional[Recrutador]:
    return (
        db.query(Recrutador)
        .filter((Recrutador.email == identificador) | (Recrutador.login == identificador))
        .first()
    )


def autenticar(db: Session, identificador: str, senha: str) -> Optional[Recrutador]:
    existente = buscar_por_email_ou_login(db, identificador)

    if existente and existente.ativo and verificar_senha(senha, existente.senha_hash):
        return existente

    codigo = identificador.split("@")[0] if "@" in identificador else identificador
    ad_user = autenticar_no_ad(codigo, senha)
    if not ad_user:
        return None

    if existente:
        if not existente.ativo:
            return None
        if ad_user["nome"]:
            existente.nome = ad_user["nome"]
        if ad_user["email"]:
            existente.email = ad_user["email"]
        db.commit()
        db.refresh(existente)
        return existente

    logger.info("usuario_provisionado_via_ad codigo=%s", ad_user["codigo"])
    novo = Recrutador(
        nome=ad_user["nome"] or ad_user["codigo"],
        email=ad_user["email"] or f"{ad_user['codigo']}@arqplast.com.br",
        login=ad_user["codigo"],
        senha_hash=None,
        perfil="recrutador",
        ativo=True,
    )
    db.add(novo)
    db.commit()
    db.refresh(novo)
    return novo
