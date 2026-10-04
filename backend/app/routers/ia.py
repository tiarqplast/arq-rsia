import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import config
from ..auditoria import registrar_auditoria
from ..database import get_db
from ..llm_gateway import (
    CHAVE_MODO_LLM,
    MODO_PADRAO_TAREFA,
    PREFIXO_MODO_TAREFA,
    TAREFAS_IAAP,
    configuracao_publica,
    hash_prompt,
    modo_configurado_tarefa,
    modo_llm_global,
    modo_llm_tarefa,
    normalizar_modo_llm,
    tarefa_versionada,
)
from ..models import ConfiguracaoSistema, ExecucaoLLM, Recrutador
from ..security import get_admin_atual, get_recrutador_atual

router = APIRouter(prefix="/api/ia", tags=["ia"])


class ModoLLMInput(BaseModel):
    modo: str


DIAS_DESEMPENHO = 30


def _rotulo_modo(modo: str) -> str:
    return {
        "automatico": "Automático (IAAP local, depois secundário)",
        "local": "IAAP local",
        "secundario": config.LLM_SECONDARY_NAME,
        "secundario_local": f"{config.LLM_SECONDARY_NAME}, depois IAAP local",
        MODO_PADRAO_TAREFA: "Modo geral",
    }.get(modo, modo)


def _salvar_configuracao(db: Session, chave: str, valor: str, responsavel: str) -> None:
    registro = db.get(ConfiguracaoSistema, chave)
    if registro:
        registro.valor = valor
        registro.atualizado_por = responsavel
    else:
        db.add(ConfiguracaoSistema(chave=chave, valor=valor, atualizado_por=responsavel))


def _desempenho_por_tarefa(db: Session) -> dict:
    """Execuções dos últimos 30 dias por tarefa (sem o sufixo de versão) e por
    provedor: quantidade, falhas e tempo médio das que deram certo."""
    desde = datetime.utcnow() - timedelta(days=DIAS_DESEMPENHO)
    linhas = (
        db.query(ExecucaoLLM.tarefa, ExecucaoLLM.provedor_usado, ExecucaoLLM.sucesso, ExecucaoLLM.duracao_ms)
        .filter(ExecucaoLLM.criado_em >= desde)
        .all()
    )
    resultado: dict = {}
    for tarefa, provedor, sucesso, duracao in linhas:
        chave = re.sub(r"\.v\d+$", "", tarefa)
        if chave not in TAREFAS_IAAP:
            continue
        dados = resultado.setdefault(chave, {"execucoes": 0, "falhas": 0, "provedores": {}})
        dados["execucoes"] += 1
        if not sucesso:
            dados["falhas"] += 1
            continue
        item = dados["provedores"].setdefault(provedor, {"execucoes": 0, "soma_ms": 0})
        item["execucoes"] += 1
        item["soma_ms"] += duracao or 0
    for dados in resultado.values():
        dados["provedores"] = {
            provedor: {"execucoes": item["execucoes"], "tempo_medio_ms": round(item["soma_ms"] / item["execucoes"])}
            for provedor, item in dados["provedores"].items()
        }
    return resultado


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
    _salvar_configuracao(db, CHAVE_MODO_LLM, novo, admin.nome)
    if novo != anterior:
        registrar_auditoria(db, "alterou modelo da IAAP", "sistema", None,
                            f"Alterou o modelo da IAAP de {_rotulo_modo(anterior)} para {_rotulo_modo(novo)}, para todos os usuários.",
                            admin.nome)
    db.commit()
    return configuracao_publica(db)


@router.get("/tarefas")
def listar_tarefas_ia(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    """Modo de cada tarefa da IAAP (Configurações › IAAP), com o desempenho
    recente para ajudar na escolha."""
    desempenho = _desempenho_por_tarefa(db)
    registros = {
        r.chave: r for r in db.query(ConfiguracaoSistema).filter(ConfiguracaoSistema.chave.like(PREFIXO_MODO_TAREFA + "%"))
    }
    return {
        "modo_geral": modo_llm_global(db),
        "secundario_configurado": config.LLM_SECONDARY_CONFIGURED,
        "nome_secundario": config.LLM_SECONDARY_NAME,
        "modelo_local": config.OLLAMA_MODEL,
        "modelo_secundario": config.LLM_SECONDARY_MODEL if config.LLM_SECONDARY_CONFIGURED else None,
        "dias_desempenho": DIAS_DESEMPENHO,
        "tarefas": [
            {
                "chave": chave,
                **{campo: valor for campo, valor in info.items() if campo != "prompt"},
                "tarefa_registrada": tarefa_versionada(chave),
                "prompt_hash": hash_prompt(chave),
                "modo": modo_configurado_tarefa(db, chave),
                "modo_efetivo": modo_llm_tarefa(db, chave),
                "atualizado_em": registros[PREFIXO_MODO_TAREFA + chave].atualizado_em if PREFIXO_MODO_TAREFA + chave in registros else None,
                "atualizado_por": registros[PREFIXO_MODO_TAREFA + chave].atualizado_por if PREFIXO_MODO_TAREFA + chave in registros else None,
                "desempenho": desempenho.get(chave, {"execucoes": 0, "falhas": 0, "provedores": {}}),
            }
            for chave, info in TAREFAS_IAAP.items()
        ],
    }


@router.put("/tarefas/{chave}")
def alterar_modo_tarefa(
    chave: str, payload: ModoLLMInput, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)
):
    """Define o modo de uma tarefa ("padrao" volta a seguir o modo geral).
    Análises que já estão na fila mantêm o modo com que foram pedidas."""
    if chave not in TAREFAS_IAAP:
        raise HTTPException(status_code=404, detail="Tarefa da IAAP não encontrada.")
    novo = (payload.modo or "").strip().lower()
    if novo != MODO_PADRAO_TAREFA:
        novo = normalizar_modo_llm(novo)
    anterior = modo_configurado_tarefa(db, chave)
    _salvar_configuracao(db, PREFIXO_MODO_TAREFA + chave, novo, admin.nome)
    if novo != anterior:
        registrar_auditoria(db, "alterou modelo da IAAP", "sistema", None,
                            f'Alterou o modelo da IAAP da tarefa "{TAREFAS_IAAP[chave]["nome"]}" de '
                            f"{_rotulo_modo(anterior)} para {_rotulo_modo(novo)}.",
                            admin.nome)
    db.commit()
    return listar_tarefas_ia(db, admin)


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
            "prompt_hash": linha.prompt_hash,
            "criado_em": linha.criado_em,
        }
        for linha in linhas
    ]
