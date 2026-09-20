from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditoriaEvento, Recrutador
from ..security import exigir_permissao

router = APIRouter(prefix="/api/auditoria", tags=["auditoria"])


@router.get("")
def listar_eventos(limite: int = 20, entidade: Optional[str] = None, db: Session = Depends(get_db), _recrutador: Recrutador = Depends(exigir_permissao("dashboard"))):
    limite = max(1, min(limite, 100))
    consulta = db.query(AuditoriaEvento)
    if entidade:
        consulta = consulta.filter(AuditoriaEvento.entidade == entidade)
    return [
        {"id": e.id, "acao": e.acao, "entidade": e.entidade, "entidade_id": e.entidade_id, "descricao": e.descricao, "responsavel": e.responsavel, "criado_em": e.criado_em}
        for e in consulta.order_by(AuditoriaEvento.criado_em.desc()).limit(limite).all()
    ]
