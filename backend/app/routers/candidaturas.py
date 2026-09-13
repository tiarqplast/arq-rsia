from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Candidato, Candidatura, Recrutador, Vaga
from ..schemas import CandidaturaCreate, CandidaturaOut
from ..security import get_candidato_atual, get_recrutador_atual

router = APIRouter(prefix="/api/candidaturas", tags=["candidaturas"])


@router.post("", response_model=CandidaturaOut, status_code=201)
def candidatar(
    payload: CandidaturaCreate,
    db: Session = Depends(get_db),
    candidato: Candidato = Depends(get_candidato_atual),
):
    vaga = db.get(Vaga, payload.vaga_id)
    if not vaga or vaga.status != "aberta":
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
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    return db.query(Candidatura).order_by(Candidatura.id.desc()).all()


@router.get("/stats")
def stats(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    total = db.query(Candidatura).count()
    ativas = db.query(Candidatura).filter(Candidatura.status == "ativa").count()
    total_vagas = db.query(Vaga).count()
    taxa = round(total / total_vagas, 1) if total_vagas else 0
    return {"total": total, "ativas": ativas, "taxa_por_vaga": taxa}
