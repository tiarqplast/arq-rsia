from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..llm_gateway import configuracao_publica
from ..models import ExecucaoLLM, Recrutador
from ..security import get_admin_atual, get_recrutador_atual

router = APIRouter(prefix="/api/ia", tags=["ia"])


@router.get("/configuracao")
def obter_configuracao_ia(_recrutador: Recrutador = Depends(get_recrutador_atual)):
    return configuracao_publica()


@router.get("/execucoes")
def listar_execucoes_ia(
    limite: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: Recrutador = Depends(get_admin_atual),
):
    linhas = db.query(ExecucaoLLM).order_by(ExecucaoLLM.criado_em.desc()).limit(limite).all()
    return [
        {
            "id": linha.id,
            "tarefa": linha.tarefa,
            "modo_solicitado": linha.modo_solicitado,
            "provedor_usado": linha.provedor_usado,
            "modelo_usado": linha.modelo_usado,
            "fallback_utilizado": linha.fallback_utilizado,
            "sucesso": linha.sucesso,
            "erro": linha.erro,
            "duracao_ms": linha.duracao_ms,
            "criado_em": linha.criado_em,
        }
        for linha in linhas
    ]
