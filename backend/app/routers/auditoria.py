from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditoriaEvento, Recrutador
from ..security import get_admin_atual

router = APIRouter(prefix="/api/auditoria", tags=["auditoria"])

LIMITE_MAXIMO = 1000


# Só administradores: a trilha expõe ações de todos os usuários (backups,
# restaurações, exclusões) — mesmo critério de Configurações e Recrutadores.
@router.get("")
def listar_eventos(limite: int = 200, entidade: Optional[str] = None, db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    limite = max(1, min(limite, LIMITE_MAXIMO))
    consulta = db.query(AuditoriaEvento)
    if entidade:
        consulta = consulta.filter(AuditoriaEvento.entidade == entidade)
    return [
        {"id": e.id, "acao": e.acao, "entidade": e.entidade, "entidade_id": e.entidade_id, "descricao": e.descricao, "responsavel": e.responsavel, "criado_em": e.criado_em}
        for e in consulta.order_by(AuditoriaEvento.criado_em.desc(), AuditoriaEvento.id.desc()).limit(limite).all()
    ]
