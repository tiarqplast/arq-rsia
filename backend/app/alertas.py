"""Alertas para o RH, exibidos no sino do cabeçalho do painel.

Quem tem acesso ao Banco de Talentos vê os alertas pendentes; quem pode
editá-lo marca como resolvido (rotas em app/routers/alertas.py). O alerta é
criado na mesma transação da ação que o originou.
"""
import json
from typing import Optional

from sqlalchemy.orm import Session

from .models import Alerta

TIPO_CANDIDATURA_RECUSADA = "candidatura_recusada"
TIPO_EMAIL_CURRICULO_ERRO = "email_curriculo_erro"


def criar_alerta(
    db: Session, tipo: str, titulo: str, mensagem: str,
    candidato_id: Optional[int] = None, dados: Optional[dict] = None,
) -> Alerta:
    alerta = Alerta(
        tipo=tipo, titulo=titulo, mensagem=mensagem, candidato_id=candidato_id,
        dados=json.dumps(dados, ensure_ascii=False) if dados else None,
    )
    db.add(alerta)
    return alerta
