import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auditoria import registrar_auditoria
from ..database import get_db
from ..models import Alerta, Recrutador
from ..security import exigir_permissao

router = APIRouter(prefix="/api/alertas", tags=["alertas"])


def _serializar(alerta: Alerta) -> dict:
    try:
        dados = json.loads(alerta.dados) if alerta.dados else {}
    except ValueError:
        dados = {}
    return {
        "id": alerta.id, "tipo": alerta.tipo, "titulo": alerta.titulo, "mensagem": alerta.mensagem,
        "candidato_id": alerta.candidato_id, "dados": dados, "status": alerta.status,
        "criado_em": alerta.criado_em, "resolvido_em": alerta.resolvido_em, "resolvido_por": alerta.resolvido_por,
    }


@router.get("")
def listar_alertas(
    status: Optional[str] = "pendente",
    limite: int = 50,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("banco_talentos")),
):
    """Pendentes (padrão) ou resolvidos, mais recentes primeiro, com o total
    de pendentes para o contador do sino."""
    consulta = db.query(Alerta)
    if status in {"pendente", "resolvido"}:
        consulta = consulta.filter(Alerta.status == status)
    ordem = Alerta.resolvido_em.desc() if status == "resolvido" else Alerta.criado_em.desc()
    alertas = consulta.order_by(ordem, Alerta.id.desc()).limit(max(1, min(limite, 200))).all()
    pendentes = db.query(Alerta).filter(Alerta.status == "pendente").count()
    return {"pendentes": pendentes, "alertas": [_serializar(a) for a in alertas]}


@router.post("/{alerta_id}/resolver")
def resolver_alerta(
    alerta_id: int,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("banco_talentos", editar=True)),
):
    alerta = db.get(Alerta, alerta_id)
    if not alerta:
        raise HTTPException(status_code=404, detail="Alerta não encontrado")
    if alerta.status != "resolvido":
        alerta.status = "resolvido"
        alerta.resolvido_em = datetime.utcnow()
        alerta.resolvido_por = recrutador.nome
        registrar_auditoria(
            db, "resolveu alerta", "alerta", alerta.id, f'Marcou como resolvido o alerta "{alerta.titulo}".', recrutador.nome,
        )
        db.commit()
    return _serializar(alerta)
