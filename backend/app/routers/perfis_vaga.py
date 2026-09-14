from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import PerfilVaga, Recrutador
from ..schemas import PerfilVagaCreate, PerfilVagaOut, PerfilVagaUpdate
from ..security import get_recrutador_atual

router = APIRouter(prefix="/api/perfis-vaga", tags=["perfis-vaga"])


@router.get("", response_model=list[PerfilVagaOut])
def listar_perfis_vaga(db: Session = Depends(get_db), _recrutador: Recrutador = Depends(get_recrutador_atual)):
    return db.query(PerfilVaga).order_by(PerfilVaga.titulo).all()


@router.post("", response_model=PerfilVagaOut, status_code=201)
def criar_perfil_vaga(
    payload: PerfilVagaCreate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    if db.query(PerfilVaga).filter(PerfilVaga.titulo == payload.titulo).first():
        raise HTTPException(status_code=409, detail="Já existe um perfil de vaga com esse título")
    perfil = PerfilVaga(**payload.dict())
    db.add(perfil)
    db.commit()
    db.refresh(perfil)
    return perfil


@router.put("/{perfil_id}", response_model=PerfilVagaOut)
def atualizar_perfil_vaga(
    perfil_id: int,
    payload: PerfilVagaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    perfil = db.get(PerfilVaga, perfil_id)
    if not perfil:
        raise HTTPException(status_code=404, detail="Perfil de vaga não encontrado")

    dados = payload.dict(exclude_unset=True)
    novo_titulo = dados.get("titulo")
    if novo_titulo and novo_titulo != perfil.titulo:
        if db.query(PerfilVaga).filter(PerfilVaga.titulo == novo_titulo).first():
            raise HTTPException(status_code=409, detail="Já existe um perfil de vaga com esse título")

    for field, value in dados.items():
        setattr(perfil, field, value)
    db.commit()
    db.refresh(perfil)
    return perfil


@router.delete("/{perfil_id}", status_code=204)
def remover_perfil_vaga(
    perfil_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    perfil = db.get(PerfilVaga, perfil_id)
    if not perfil:
        raise HTTPException(status_code=404, detail="Perfil de vaga não encontrado")
    db.delete(perfil)
    db.commit()
