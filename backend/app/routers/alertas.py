import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import alertas as servico
from ..auditoria import registrar_auditoria
from ..database import get_db
from ..models import Alerta, PerfilAcesso, Recrutador
from ..security import get_admin_atual, get_recrutador_atual

router = APIRouter(prefix="/api/alertas", tags=["alertas"])


class ConfiguracaoAlertaIn(BaseModel):
    ativo: bool
    perfis: list[str]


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
    recrutador: Recrutador = Depends(get_recrutador_atual),
):
    """Só os tipos ativos que o perfil do usuário recebe. `recebe` indica se
    o sino deve aparecer; `pendentes` alimenta o contador."""
    servico.verificar_pendencias(db)
    tipos = servico.tipos_recebidos(db, recrutador.perfil)
    if not tipos:
        return {"recebe": False, "pendentes": 0, "alertas": []}
    consulta = db.query(Alerta).filter(Alerta.tipo.in_(tipos))
    pendentes = consulta.filter(Alerta.status == "pendente").count()
    if status in {"pendente", "resolvido"}:
        consulta = consulta.filter(Alerta.status == status)
    ordem = Alerta.resolvido_em.desc() if status == "resolvido" else Alerta.criado_em.desc()
    alertas = consulta.order_by(ordem, Alerta.id.desc()).limit(max(1, min(limite, 200))).all()
    return {"recebe": True, "pendentes": pendentes, "alertas": [_serializar(a) for a in alertas]}


@router.post("/{alerta_id}/resolver")
def resolver_alerta(
    alerta_id: int,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(get_recrutador_atual),
):
    alerta = db.get(Alerta, alerta_id)
    if not alerta or alerta.tipo not in servico.tipos_recebidos(db, recrutador.perfil):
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


@router.get("/configuracao")
def listar_configuracao(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    """Catálogo para Configurações › Alertas."""
    config = servico.configuracao(db)
    pendentes = dict(
        db.query(Alerta.tipo, func.count(Alerta.id)).filter(Alerta.status == "pendente").group_by(Alerta.tipo).all()
    )
    perfis = [{"codigo": p.codigo, "nome": p.nome} for p in db.query(PerfilAcesso).order_by(PerfilAcesso.nome).all()]
    tipos = [
        {"tipo": tipo, "nome": d["nome"], "descricao": d["descricao"], "grupo": d["grupo"],
         "ativo": config[tipo]["ativo"], "perfis": config[tipo]["perfis"], "personalizado": config[tipo]["personalizado"],
         "pendentes": pendentes.get(tipo, 0)}
        for tipo, d in servico.TIPOS.items()
    ]
    return {"tipos": tipos, "perfis": perfis}


@router.put("/configuracao/{tipo}")
def salvar_configuracao(
    tipo: str,
    payload: ConfiguracaoAlertaIn,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    if tipo not in servico.TIPOS:
        raise HTTPException(status_code=404, detail="Tipo de alerta não encontrado")
    validos = {codigo for (codigo,) in db.query(PerfilAcesso.codigo).all()} | {"admin"}
    perfis = list(dict.fromkeys(payload.perfis))
    invalidos = [p for p in perfis if p not in validos]
    if invalidos:
        raise HTTPException(status_code=400, detail="Perfil inexistente: " + ", ".join(invalidos))
    if payload.ativo and not perfis:
        raise HTTPException(status_code=400, detail="Escolha ao menos um perfil para receber o alerta ativo.")

    anterior = servico.configuracao(db)[tipo]
    servico.salvar_configuracao(db, tipo, payload.ativo, perfis, admin.nome)
    mudancas = []
    if anterior["ativo"] != payload.ativo:
        mudancas.append("ativado" if payload.ativo else "desativado")
    if set(anterior["perfis"]) != set(perfis):
        mudancas.append(f"perfis: {', '.join(anterior['perfis']) or 'nenhum'} → {', '.join(perfis) or 'nenhum'}")
    if mudancas:
        registrar_auditoria(
            db, "configurou alerta", "alerta", None,
            f'Alerta "{servico.TIPOS[tipo]["nome"]}": {"; ".join(mudancas)}.', admin.nome,
        )
    db.commit()
    return {"tipo": tipo, "ativo": payload.ativo, "perfis": perfis}
