from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import STATUS_VAGA_VALIDOS, Recrutador, Vaga, gerar_codigo_vaga
from ..schemas import VagaCreate, VagaOut, VagaUpdate
from ..security import get_recrutador_atual

router = APIRouter(prefix="/api", tags=["vagas"])

# "publicada" é o equivalente, no novo workflow, ao antigo status "aberta":
# a vaga fica visível para candidatos no site público.
STATUS_PUBLICO_PADRAO = "publicada"


def _validar_vaga(dados: dict):
    status = dados.get("status")
    if status is not None and status not in STATUS_VAGA_VALIDOS:
        raise HTTPException(status_code=400, detail="Status inválido — valores aceitos: " + ", ".join(STATUS_VAGA_VALIDOS))

    quantidade = dados.get("quantidade")
    if quantidade is not None and quantidade < 1:
        raise HTTPException(status_code=400, detail="Quantidade de vagas deve ser maior ou igual a 1")

    smin, smax = dados.get("salario_minimo"), dados.get("salario_maximo")
    if smin is not None and smax is not None and smax < smin:
        raise HTTPException(status_code=400, detail="Salário máximo deve ser maior ou igual ao salário mínimo")


@router.get("/vagas", response_model=list[VagaOut])
def listar_vagas(area: Optional[str] = None, status: Optional[str] = STATUS_PUBLICO_PADRAO, db: Session = Depends(get_db)):
    query = db.query(Vaga)
    if status and status != "all":
        query = query.filter(Vaga.status == status)
    if area:
        query = query.filter(Vaga.area == area)
    return query.order_by(Vaga.id).all()


@router.get("/vagas/{vaga_id}", response_model=VagaOut)
def obter_vaga(vaga_id: int, db: Session = Depends(get_db)):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    return vaga


@router.post("/vagas", response_model=VagaOut, status_code=201)
def criar_vaga(
    payload: VagaCreate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    dados = payload.dict()
    _validar_vaga(dados)
    vaga = Vaga(**dados)
    if vaga.status == STATUS_PUBLICO_PADRAO:
        vaga.publicado_em = datetime.utcnow()
    db.add(vaga)
    db.commit()
    db.refresh(vaga)

    vaga.codigo = gerar_codigo_vaga(vaga)
    db.commit()
    db.refresh(vaga)
    return vaga


@router.put("/vagas/{vaga_id}", response_model=VagaOut)
def atualizar_vaga(
    vaga_id: int,
    payload: VagaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")

    dados = payload.dict(exclude_unset=True)
    smin = dados.get("salario_minimo", vaga.salario_minimo)
    smax = dados.get("salario_maximo", vaga.salario_maximo)
    _validar_vaga({**dados, "salario_minimo": smin, "salario_maximo": smax})

    for field, value in dados.items():
        setattr(vaga, field, value)
    if vaga.status == STATUS_PUBLICO_PADRAO and vaga.publicado_em is None:
        vaga.publicado_em = datetime.utcnow()
    db.commit()
    db.refresh(vaga)
    return vaga


@router.delete("/vagas/{vaga_id}", status_code=204)
def remover_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    db.delete(vaga)
    db.commit()


@router.get("/areas")
def listar_areas(db: Session = Depends(get_db)):
    rows = db.query(Vaga.area).filter(Vaga.status == STATUS_PUBLICO_PADRAO).all()
    counts: dict[str, int] = {}
    for (area,) in rows:
        counts[area] = counts.get(area, 0) + 1
    return [{"area": area, "total": total} for area, total in counts.items()]


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    publicadas = db.query(Vaga).filter(Vaga.status == STATUS_PUBLICO_PADRAO).all()
    localizacoes = {v.localizacao for v in publicadas}
    return {
        "total_abertas": len(publicadas),
        "total_unidades": len(localizacoes) or 1,
    }
