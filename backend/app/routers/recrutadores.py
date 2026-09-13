from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Recrutador
from ..schemas import RecrutadorCreate, RecrutadorOut, RecrutadorUpdate
from ..security import get_admin_atual, hash_senha

router = APIRouter(prefix="/api/recrutadores", tags=["recrutadores"])

PERFIS_VALIDOS = {"recrutador", "admin"}


def _validar_perfil(perfil: str):
    if perfil not in PERFIS_VALIDOS:
        raise HTTPException(status_code=400, detail="Perfil inválido — use 'recrutador' ou 'admin'")


def _admins_ativos_restantes(db: Session, ignorar_id: int) -> int:
    return (
        db.query(Recrutador)
        .filter(Recrutador.perfil == "admin", Recrutador.ativo.is_(True), Recrutador.id != ignorar_id)
        .count()
    )


@router.get("", response_model=list[RecrutadorOut])
def listar_recrutadores(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    return db.query(Recrutador).order_by(Recrutador.id).all()


@router.post("", response_model=RecrutadorOut, status_code=201)
def criar_recrutador(
    payload: RecrutadorCreate,
    db: Session = Depends(get_db),
    _admin: Recrutador = Depends(get_admin_atual),
):
    _validar_perfil(payload.perfil)
    if not payload.login and not payload.senha:
        raise HTTPException(status_code=400, detail="Informe um login do AD ou uma senha local")

    filtros = [Recrutador.email == payload.email]
    if payload.login:
        filtros.append(Recrutador.login == payload.login)
    if db.query(Recrutador).filter(or_(*filtros)).first():
        raise HTTPException(status_code=409, detail="Já existe um recrutador com esse e-mail ou login")

    recrutador = Recrutador(
        nome=payload.nome,
        email=payload.email,
        login=payload.login,
        senha_hash=hash_senha(payload.senha) if payload.senha else None,
        perfil=payload.perfil,
        ativo=True,
    )
    db.add(recrutador)
    db.commit()
    db.refresh(recrutador)
    return recrutador


@router.put("/{recrutador_id}", response_model=RecrutadorOut)
def atualizar_recrutador(
    recrutador_id: int,
    payload: RecrutadorUpdate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    recrutador = db.get(Recrutador, recrutador_id)
    if not recrutador:
        raise HTTPException(status_code=404, detail="Recrutador não encontrado")

    dados = payload.dict(exclude_unset=True)
    if "perfil" in dados:
        _validar_perfil(dados["perfil"])

    rebaixando = dados.get("perfil") not in (None, "admin") and recrutador.perfil == "admin"
    desativando = dados.get("ativo") is False and recrutador.perfil == "admin"
    if (rebaixando or desativando) and _admins_ativos_restantes(db, recrutador.id) == 0:
        raise HTTPException(status_code=400, detail="Não é possível remover o último administrador ativo")

    senha = dados.pop("senha", None)
    for field, value in dados.items():
        setattr(recrutador, field, value)
    if senha:
        recrutador.senha_hash = hash_senha(senha)

    db.commit()
    db.refresh(recrutador)
    return recrutador


@router.delete("/{recrutador_id}", status_code=204)
def remover_recrutador(
    recrutador_id: int,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    recrutador = db.get(Recrutador, recrutador_id)
    if not recrutador:
        raise HTTPException(status_code=404, detail="Recrutador não encontrado")
    if recrutador.id == admin.id:
        raise HTTPException(status_code=400, detail="Você não pode excluir sua própria conta")
    if recrutador.perfil == "admin" and _admins_ativos_restantes(db, recrutador.id) == 0:
        raise HTTPException(status_code=400, detail="Não é possível excluir o último administrador")

    db.delete(recrutador)
    db.commit()
