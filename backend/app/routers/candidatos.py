from typing import Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Candidato, Candidatura, Vaga
from ..schemas import CandidatoAuthResponse, CandidatoCadastro, CandidatoLogin, CandidatoOut
from ..security import criar_token_candidato, get_candidato_atual, hash_senha, verificar_senha

router = APIRouter(prefix="/api/candidatos", tags=["candidatos"])


def _registrar_candidatura_se_pedido(db: Session, candidato: Candidato, vaga_id: Optional[int]) -> Tuple[bool, bool]:
    """Retorna (candidatura_registrada, ja_candidatado)."""
    if not vaga_id:
        return False, False

    vaga = db.get(Vaga, vaga_id)
    if not vaga or vaga.status != "aberta":
        raise HTTPException(status_code=400, detail="Vaga inválida ou não está mais aberta")

    existente = (
        db.query(Candidatura)
        .filter(Candidatura.candidato_id == candidato.id, Candidatura.vaga_id == vaga_id)
        .first()
    )
    if existente:
        return False, True

    db.add(Candidatura(candidato_id=candidato.id, vaga_id=vaga_id))
    db.commit()
    return True, False


@router.post("/cadastro", response_model=CandidatoAuthResponse, status_code=201)
def cadastro(payload: CandidatoCadastro, db: Session = Depends(get_db)):
    existente = (
        db.query(Candidato)
        .filter(or_(Candidato.email == payload.email, Candidato.cpf == payload.cpf))
        .first()
    )
    if existente:
        raise HTTPException(status_code=409, detail="Já existe um cadastro com este e-mail ou CPF")

    candidato = Candidato(
        nome=payload.nome,
        email=payload.email,
        cpf=payload.cpf,
        senha_hash=hash_senha(payload.senha),
        genero=payload.genero,
        pais=payload.pais,
        nascimento=payload.nascimento,
        telefone=payload.telefone,
        cep=payload.cep,
        estado=payload.estado,
        cidade=payload.cidade,
    )
    db.add(candidato)
    db.commit()
    db.refresh(candidato)

    registrada, ja_existia = _registrar_candidatura_se_pedido(db, candidato, payload.vaga_id)
    token = criar_token_candidato(candidato)
    return CandidatoAuthResponse(
        access_token=token, nome=candidato.nome, candidatura_registrada=registrada, ja_candidatado=ja_existia
    )


@router.post("/login", response_model=CandidatoAuthResponse)
def login(payload: CandidatoLogin, db: Session = Depends(get_db)):
    candidato = (
        db.query(Candidato)
        .filter(or_(Candidato.email == payload.identificador, Candidato.cpf == payload.identificador))
        .first()
    )
    if not candidato or not verificar_senha(payload.senha, candidato.senha_hash):
        raise HTTPException(status_code=401, detail="E-mail/CPF ou senha inválidos")

    registrada, ja_existia = _registrar_candidatura_se_pedido(db, candidato, payload.vaga_id)
    token = criar_token_candidato(candidato)
    return CandidatoAuthResponse(
        access_token=token, nome=candidato.nome, candidatura_registrada=registrada, ja_candidatado=ja_existia
    )


@router.get("/me", response_model=CandidatoOut)
def me(candidato: Candidato = Depends(get_candidato_atual)):
    return candidato
