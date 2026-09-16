from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth_service import autenticar
from ..database import get_db
from ..models import Recrutador
from ..schemas import LoginRequest, RecrutadorOut, TokenResponse
from ..security import criar_token, get_recrutador_atual, hash_senha, permissoes_recrutador, verificar_senha

router = APIRouter(prefix="/api/auth", tags=["auth"])


class TrocarSenhaRequest(BaseModel):
    senha_atual: str
    senha_nova: str


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    recrutador = autenticar(db, payload.email, payload.senha)
    if not recrutador:
        raise HTTPException(status_code=401, detail="Login ou senha incorretos")
    token = criar_token(recrutador)
    return TokenResponse(
        access_token=token, nome=recrutador.nome, email=recrutador.email, perfil=recrutador.perfil,
        permissoes=permissoes_recrutador(db, recrutador),
    )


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
