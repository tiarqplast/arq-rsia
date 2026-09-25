from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import config
from ..auditoria import registrar_auditoria
from ..database import get_db
from ..llm_gateway import CHAVE_MODO_LLM, configuracao_publica, modo_llm_global, normalizar_modo_llm
from ..models import ConfiguracaoSistema, ExecucaoLLM, Recrutador
from ..security import get_admin_atual, get_recrutador_atual

router = APIRouter(prefix="/api/ia", tags=["ia"])


class ModoLLMInput(BaseModel):
    modo: str


def _rotulo_modo(modo: str) -> str:
    return {"automatico": "Automático", "local": "IAAP local", "secundario": config.LLM_SECONDARY_NAME}.get(modo, modo)


@router.get("/configuracao")
def obter_configuracao_ia(db: Session = Depends(get_db), _recrutador: Recrutador = Depends(get_recrutador_atual)):
    return configuracao_publica(db)


@router.put("/configuracao/modo")
def alterar_modo_ia(payload: ModoLLMInput, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    """Só o admin escolhe o modelo da IAAP; a escolha vale para todos os
    usuários e para as próximas análises (as que já estão na fila mantêm o
    modo com que foram pedidas)."""
    novo = normalizar_modo_llm(payload.modo)
    anterior = modo_llm_global(db)
    registro = db.get(ConfiguracaoSistema, CHAVE_MODO_LLM)
    if registro:
        registro.valor = novo
        registro.atualizado_por = admin.nome
    else:
        db.add(ConfiguracaoSistema(chave=CHAVE_MODO_LLM, valor=novo, atualizado_por=admin.nome))
    if novo != anterior:
        registrar_auditoria(db, "alterou modelo da IAAP", "sistema", None,
                            f"Alterou o modelo da IAAP de {_rotulo_modo(anterior)} para {_rotulo_modo(novo)}, para todos os usuários.",
                            admin.nome)
    db.commit()
    return configuracao_publica(db)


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
