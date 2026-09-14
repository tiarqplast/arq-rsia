from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import STATUS_CANDIDATURA_VALIDOS, Candidato, Candidatura, Recrutador, Vaga
from ..schemas import CandidaturaCreate, CandidaturaOut, CandidaturaUpdate
from ..security import get_candidato_atual, get_recrutador_atual
from .vagas import STATUS_PUBLICO_PADRAO

router = APIRouter(prefix="/api/candidaturas", tags=["candidaturas"])


def _com_candidato(candidatura: Candidatura, candidato: Candidato) -> CandidaturaOut:
    return CandidaturaOut(
        id=candidatura.id,
        vaga_id=candidatura.vaga_id,
        status=candidatura.status,
        criado_em=candidatura.criado_em,
        candidato_id=candidato.id,
        candidato_nome=candidato.nome,
        candidato_email=candidato.email,
        candidato_telefone=candidato.telefone,
    )


@router.post("", response_model=CandidaturaOut, status_code=201)
def candidatar(
    payload: CandidaturaCreate,
    db: Session = Depends(get_db),
    candidato: Candidato = Depends(get_candidato_atual),
):
    vaga = db.get(Vaga, payload.vaga_id)
    if not vaga or vaga.status != STATUS_PUBLICO_PADRAO:
        raise HTTPException(status_code=400, detail="Vaga inválida ou não está mais aberta")

    existente = (
        db.query(Candidatura)
        .filter(Candidatura.candidato_id == candidato.id, Candidatura.vaga_id == payload.vaga_id)
        .first()
    )
    if existente:
        raise HTTPException(status_code=409, detail="Você já se candidatou a esta vaga")

    candidatura = Candidatura(candidato_id=candidato.id, vaga_id=payload.vaga_id)
    db.add(candidatura)
    db.commit()
    db.refresh(candidatura)
    return candidatura


@router.get("/minhas", response_model=list[CandidaturaOut])
def minhas_candidaturas(
    db: Session = Depends(get_db),
    candidato: Candidato = Depends(get_candidato_atual),
):
    return (
        db.query(Candidatura)
        .filter(Candidatura.candidato_id == candidato.id)
        .order_by(Candidatura.id.desc())
        .all()
    )


@router.get("", response_model=list[CandidaturaOut])
def listar_todas(
    vaga_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    query = db.query(Candidatura, Candidato).join(Candidato, Candidatura.candidato_id == Candidato.id)
    if vaga_id is not None:
        query = query.filter(Candidatura.vaga_id == vaga_id)
    rows = query.order_by(Candidatura.id.desc()).all()
    return [_com_candidato(candidatura, candidato) for candidatura, candidato in rows]


@router.put("/{candidatura_id}", response_model=CandidaturaOut)
def atualizar_status_candidatura(
    candidatura_id: int,
    payload: CandidaturaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    candidatura = db.get(Candidatura, candidatura_id)
    if not candidatura:
        raise HTTPException(status_code=404, detail="Candidatura não encontrada")
    if payload.status not in STATUS_CANDIDATURA_VALIDOS:
        raise HTTPException(
            status_code=400,
            detail="Status inválido — valores aceitos: " + ", ".join(STATUS_CANDIDATURA_VALIDOS),
        )
    candidatura.status = payload.status
    db.commit()
    db.refresh(candidatura)
    candidato = db.get(Candidato, candidatura.candidato_id)
    return _com_candidato(candidatura, candidato)


@router.get("/stats")
def stats(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    total = db.query(Candidatura).count()
    ativas = db.query(Candidatura).filter(Candidatura.status != "reprovado").count()
    total_vagas = db.query(Vaga).count()
    taxa = round(total / total_vagas, 1) if total_vagas else 0
    return {"total": total, "ativas": ativas, "taxa_por_vaga": taxa}
