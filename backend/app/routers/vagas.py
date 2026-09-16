from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import STATUS_VAGA_VALIDOS, Candidatura, Recrutador, Vaga, gerar_codigo_vaga
from ..schemas import VagaBase, VagaCreate, VagaOut, VagaUpdate
from ..security import exigir_permissao, get_recrutador_atual, get_recrutador_opcional, permissoes_recrutador

router = APIRouter(prefix="/api", tags=["vagas"])

# "publicada" é o equivalente, no novo workflow, ao antigo status "aberta":
# a vaga fica visível para candidatos no site público.
STATUS_PUBLICO_PADRAO = "publicada"


def _validar_vaga(dados: dict, vaga_atual: Optional[Vaga] = None):
    status = dados.get("status")
    if status is not None and status not in STATUS_VAGA_VALIDOS:
        raise HTTPException(status_code=400, detail="Status inválido — valores aceitos: " + ", ".join(STATUS_VAGA_VALIDOS))

    quantidade = dados.get("quantidade")
    if quantidade is not None:
        if quantidade < 1:
            raise HTTPException(status_code=400, detail="Quantidade de vagas deve ser maior ou igual a 1")
        preenchida = vaga_atual.quantidade_preenchida if vaga_atual else 0
        if quantidade < preenchida:
            raise HTTPException(
                status_code=400,
                detail=f"Quantidade total não pode ser menor que a quantidade já preenchida ({preenchida}).",
            )

    smin, smax = dados.get("salario_minimo"), dados.get("salario_maximo")
    if smin is not None and smax is not None and smax < smin:
        raise HTTPException(status_code=400, detail="Salário máximo deve ser maior ou igual ao salário mínimo")


def _contagem_candidatos_por_vaga(db: Session, vaga_ids: list[int]) -> dict[int, int]:
    if not vaga_ids:
        return {}
    linhas = (
        db.query(Candidatura.vaga_id, func.count(Candidatura.id))
        .filter(Candidatura.vaga_id.in_(vaga_ids))
        .group_by(Candidatura.vaga_id)
        .all()
    )
    return {vaga_id: total for vaga_id, total in linhas}


def _pode_ver_todas_vagas(db: Session, recrutador: Optional[Recrutador]) -> bool:
    if recrutador is None:
        return False
    return permissoes_recrutador(db, recrutador).get("vagas") in {"visualizar", "editar"}


@router.get("/vagas", response_model=list[VagaOut])
def listar_vagas(
    area: Optional[str] = None,
    status: Optional[str] = STATUS_PUBLICO_PADRAO,
    db: Session = Depends(get_db),
    recrutador: Optional[Recrutador] = Depends(get_recrutador_opcional),
):
    """Sem um recrutador autenticado com permissão de Vagas, a listagem só
    pode enxergar vagas com status "publicada" — qualquer outro valor de
    `status` (incluindo "all") é ignorado nesse caso."""
    if status != STATUS_PUBLICO_PADRAO and not _pode_ver_todas_vagas(db, recrutador):
        status = STATUS_PUBLICO_PADRAO

    query = db.query(Vaga)
    if status and status != "all":
        query = query.filter(Vaga.status == status)
    if area:
        query = query.filter(Vaga.area == area)
    vagas = query.order_by(Vaga.id).all()
    contagens = _contagem_candidatos_por_vaga(db, [v.id for v in vagas])
    for vaga in vagas:
        vaga.total_candidatos = contagens.get(vaga.id, 0)
    return vagas


@router.get("/vagas/{vaga_id}", response_model=VagaOut)
def obter_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    recrutador: Optional[Recrutador] = Depends(get_recrutador_opcional),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    if vaga.status != STATUS_PUBLICO_PADRAO and not _pode_ver_todas_vagas(db, recrutador):
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    vaga.total_candidatos = _contagem_candidatos_por_vaga(db, [vaga_id]).get(vaga_id, 0)
    return vaga


@router.post("/vagas/{vaga_id}/visualizar", status_code=204)
def registrar_visualizacao(vaga_id: int, db: Session = Depends(get_db)):
    """Chamado pelo site público a cada clique em 'Candidatar-se' — contador
    simples de visualizações, sem autenticação (ação do candidato anônimo)."""
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    vaga.visualizacoes = (vaga.visualizacoes or 0) + 1
    db.commit()


@router.post("/vagas", response_model=VagaOut, status_code=201)
def criar_vaga(
    payload: VagaCreate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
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


@router.post("/vagas/{vaga_id}/clonar", response_model=VagaOut, status_code=201)
def clonar_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    """Cria uma nova vaga com os mesmos dados da original, sempre como
    rascunho (nunca herda publicado_em/atualizado_em/visualizações nem o
    status de publicação — o recrutador ajusta e publica manualmente)."""
    original = db.get(Vaga, vaga_id)
    if not original:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")

    campos = list(VagaBase.model_fields.keys())
    dados = {campo: getattr(original, campo) for campo in campos}
    dados["titulo"] = dados["titulo"] + " (cópia)"
    dados["status"] = "rascunho"

    vaga = Vaga(**dados)
    db.add(vaga)
    db.commit()
    db.refresh(vaga)

    vaga.codigo = gerar_codigo_vaga(vaga)
    db.commit()
    db.refresh(vaga)
    vaga.total_candidatos = 0
    return vaga


@router.put("/vagas/{vaga_id}", response_model=VagaOut)
def atualizar_vaga(
    vaga_id: int,
    payload: VagaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")

    dados = payload.dict(exclude_unset=True)
    smin = dados.get("salario_minimo", vaga.salario_minimo)
    smax = dados.get("salario_maximo", vaga.salario_maximo)
    _validar_vaga({**dados, "salario_minimo": smin, "salario_maximo": smax}, vaga_atual=vaga)

    for field, value in dados.items():
        setattr(vaga, field, value)
    if vaga.status == STATUS_PUBLICO_PADRAO and vaga.publicado_em is None:
        vaga.publicado_em = datetime.utcnow()
    vaga.atualizado_em = datetime.utcnow()
    db.commit()
    db.refresh(vaga)
    return vaga


@router.delete("/vagas/{vaga_id}", status_code=204)
def remover_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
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
def stats(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("dashboard")),
):
    publicadas = db.query(Vaga).filter(Vaga.status == STATUS_PUBLICO_PADRAO).all()
    localizacoes = {v.localizacao for v in publicadas}
    return {
        "total_abertas": len(publicadas),
        "total_unidades": len(localizacoes) or 1,
    }
