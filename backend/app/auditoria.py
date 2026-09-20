from sqlalchemy.orm import Session

from .models import AuditoriaEvento


def registrar_auditoria(db: Session, acao: str, entidade: str, entidade_id: int | None, descricao: str, responsavel: str | None) -> None:
    """Anexa o evento à mesma transação da ação de negócio."""
    db.add(AuditoriaEvento(acao=acao, entidade=entidade, entidade_id=entidade_id, descricao=descricao, responsavel=responsavel))
