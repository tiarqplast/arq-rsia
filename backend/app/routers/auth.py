from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auditoria import registrar_auditoria
from ..auth_service import autenticar, buscar_por_email_ou_login
from ..database import get_db
from ..models import Recrutador
from ..schemas import LoginRequest, RecrutadorOut, TokenResponse
from ..security import criar_token, get_recrutador_atual, hash_senha, permissoes_recrutador, verificar_senha

router = APIRouter(prefix="/api/auth", tags=["auth"])


class TrocarSenhaRequest(BaseModel):
    senha_atual: str
    senha_nova: str


def _contexto_acesso(request: Request) -> tuple[str, str]:
    ip = request.client.host if request.client else "desconhecido"
    # O painel encaminha a API pelo proxy local. Só nesse caso confiamos no
    # cabeçalho que o próprio servidor_site.py sobrescreve com o IP remoto.
    if ip in {"127.0.0.1", "::1"}:
        encaminhado = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if encaminhado:
            ip = encaminhado
    navegador = " ".join(request.headers.get("user-agent", "não informado").split())[:180]
    return ip[:64], navegador


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    recrutador = autenticar(db, payload.email, payload.senha)
    ip, navegador = _contexto_acesso(request)
    if not recrutador:
        conta = buscar_por_email_ou_login(db, payload.email)
        identificador = payload.email.strip()[:200]
        registrar_auditoria(
            db, "login recusado", "sessao", conta.id if conta else None,
            f'Tentativa de login recusada para "{identificador}". IP: {ip}. Navegador: {navegador}.',
            identificador,
        )
        db.commit()
        raise HTTPException(status_code=401, detail="Login ou senha incorretos")
    registrar_auditoria(
        db, "login realizado", "sessao", recrutador.id,
        f'Login realizado para "{recrutador.email}" (perfil: {recrutador.perfil}). IP: {ip}. Navegador: {navegador}.',
        recrutador.nome,
    )
    db.commit()
    token = criar_token(recrutador)
    return TokenResponse(
        access_token=token, nome=recrutador.nome, email=recrutador.email, perfil=recrutador.perfil,
        permissoes=permissoes_recrutador(db, recrutador),
    )


@router.post("/logout")
def logout(
    request: Request,
    recrutador: Recrutador = Depends(get_recrutador_atual),
    db: Session = Depends(get_db),
):
    ip, navegador = _contexto_acesso(request)
    registrar_auditoria(
        db, "logout realizado", "sessao", recrutador.id,
        f'Logout realizado para "{recrutador.email}" (perfil: {recrutador.perfil}). IP: {ip}. Navegador: {navegador}.',
        recrutador.nome,
    )
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=RecrutadorOut)
def me(recrutador: Recrutador = Depends(get_recrutador_atual), db: Session = Depends(get_db)):
    return {"id": recrutador.id, "nome": recrutador.nome, "email": recrutador.email, "login": recrutador.login,
            "perfil": recrutador.perfil, "ativo": recrutador.ativo, "criado_em": recrutador.criado_em,
            "permissoes": permissoes_recrutador(db, recrutador)}


@router.post("/trocar-senha")
def trocar_senha(
    payload: TrocarSenhaRequest,
    recrutador: Recrutador = Depends(get_recrutador_atual),
    db: Session = Depends(get_db),
):
    if not recrutador.senha_hash:
        raise HTTPException(
            status_code=400,
            detail="Esta conta usa login do Active Directory — a senha é gerenciada pelo domínio.",
        )
    if not verificar_senha(payload.senha_atual, recrutador.senha_hash):
        raise HTTPException(status_code=401, detail="Senha atual incorreta")
    recrutador.senha_hash = hash_senha(payload.senha_nova)
    db.commit()
    return {"ok": True}
