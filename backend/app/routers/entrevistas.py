from datetime import datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..auditoria import registrar_auditoria
from .. import outlook_agenda
from ..models import MODALIDADES_ENTREVISTA_VALIDAS, STATUS_ENTREVISTA_VALIDOS, Candidato, Candidatura, Entrevista, Recrutador, Vaga
from ..schemas import EntrevistaCreate, EntrevistaOut, EntrevistaStatusUpdate, EntrevistaUpdate
from ..security import exigir_permissao
from ..tipos_reprovacao import obter_tipo_reprovacao_valido
from .candidaturas import _validar_transicao_status, data_entrevista_em_dia_passado, registrar_historico

router = APIRouter(prefix="/api/entrevistas", tags=["entrevistas"])


def _montar_entrevista_out(entrevista: Entrevista, candidatura: Candidatura, candidato: Candidato, vaga: Vaga) -> EntrevistaOut:
    return EntrevistaOut(
        id=entrevista.id,
        candidatura_id=entrevista.candidatura_id,
        data_hora=entrevista.data_hora,
        entrevistador=entrevista.entrevistador,
        modalidade=entrevista.modalidade,
        local_ou_link=entrevista.local_ou_link,
        status=entrevista.status,
        anotacoes=entrevista.anotacoes,
        criado_em=entrevista.criado_em,
        candidato_id=candidato.id,
        candidato_nome=candidato.nome,
        vaga_id=vaga.id,
        vaga_titulo=vaga.titulo,
        outlook_status=entrevista.outlook_status or "nao_enviado",
        outlook_organizador=entrevista.outlook_organizador,
        outlook_participantes=outlook_agenda.participantes_da_entrevista(entrevista),
        outlook_link_teams=entrevista.outlook_link_teams,
        outlook_erro=entrevista.outlook_erro,
        outlook_sincronizado_em=entrevista.outlook_sincronizado_em,
    )


def _buscar_com_join(db: Session, entrevista_id: int):
    """Devolve (entrevista, candidatura, candidato, vaga) ou None — usado
    tanto na listagem quanto para montar a resposta após criar/editar."""
    linha = (
        db.query(Entrevista, Candidatura, Candidato, Vaga)
        .join(Candidatura, Entrevista.candidatura_id == Candidatura.id)
        .join(Candidato, Candidatura.candidato_id == Candidato.id)
        .join(Vaga, Candidatura.vaga_id == Vaga.id)
        .filter(Entrevista.id == entrevista_id)
        .first()
    )
    return linha


@router.get("", response_model=list[EntrevistaOut])
def listar_entrevistas(
    inicio: Optional[datetime] = None,
    fim: Optional[datetime] = None,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("agenda_entrevistas")),
):
    """Lista para popular a Agenda de Entrevistas — `inicio`/`fim` (ISO 8601)
    filtram por `data_hora`, opcionais (sem eles, traz tudo)."""
    query = (
        db.query(Entrevista, Candidatura, Candidato, Vaga)
        .join(Candidatura, Entrevista.candidatura_id == Candidatura.id)
        .join(Candidato, Candidatura.candidato_id == Candidato.id)
        .join(Vaga, Candidatura.vaga_id == Vaga.id)
    )
    if inicio is not None:
        query = query.filter(Entrevista.data_hora >= inicio)
    if fim is not None:
        query = query.filter(Entrevista.data_hora <= fim)
    linhas = query.order_by(Entrevista.data_hora).all()
    return [_montar_entrevista_out(e, c, cand, v) for e, c, cand, v in linhas]


@router.post("", response_model=EntrevistaOut, status_code=201)
def criar_entrevista(
    payload: EntrevistaCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("agenda_entrevistas", editar=True)),
):
    """Entrevista adicional para uma candidatura que já está na etapa
    "entrevista" (ex.: 2ª fase técnica) — a primeira entrevista é criada
    junto com a transição de etapa, em PUT /api/candidaturas/{id}."""
    candidatura = db.get(Candidatura, payload.candidatura_id)
    if not candidatura:
        raise HTTPException(status_code=404, detail="Candidatura não encontrada")
    if candidatura.status != "entrevista":
        raise HTTPException(
            status_code=400,
            detail="Só é possível agendar uma nova entrevista para um candidato que está na etapa Entrevista.",
        )
    if payload.modalidade not in MODALIDADES_ENTREVISTA_VALIDAS:
        raise HTTPException(
            status_code=400,
            detail="Modalidade inválida — valores aceitos: " + ", ".join(MODALIDADES_ENTREVISTA_VALIDAS),
        )
    if data_entrevista_em_dia_passado(payload.data_hora):
        raise HTTPException(status_code=400, detail="Não é possível agendar uma entrevista em um dia passado.")

    entrevista = Entrevista(
        candidatura_id=candidatura.id,
        data_hora=payload.data_hora,
        entrevistador=payload.entrevistador.strip(),
        modalidade=payload.modalidade,
        local_ou_link=(payload.local_ou_link or "").strip() or None,
    )
    enviar_outlook = outlook_agenda.preparar_envio(db, entrevista, recrutador, payload.enviar_outlook, payload.participantes)
    db.add(entrevista)
    registrar_auditoria(db, "agendou entrevista", "entrevista", None, f"Agendou entrevista para a candidatura #{candidatura.id} em {payload.data_hora.strftime('%d/%m/%Y às %H:%M')}.", recrutador.nome)
    db.commit()
    db.refresh(entrevista)
    registrar_historico(
        db,
        candidatura.id,
        "entrevista",
        alterado_por=recrutador.nome,
        observacao="Entrevista adicional agendada para " + payload.data_hora.strftime("%d/%m/%Y às %H:%M") + ".",
    )
    if enviar_outlook:
        background_tasks.add_task(outlook_agenda.sincronizar_entrevista, entrevista.id, recrutador.nome)

    candidato = db.get(Candidato, candidatura.candidato_id)
    vaga = db.get(Vaga, candidatura.vaga_id)
    return _montar_entrevista_out(entrevista, candidatura, candidato, vaga)


@router.put("/{entrevista_id}", response_model=EntrevistaOut)
def reagendar_entrevista(
    entrevista_id: int,
    payload: EntrevistaUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("agenda_entrevistas", editar=True)),
):
    linha = _buscar_com_join(db, entrevista_id)
    if not linha:
        raise HTTPException(status_code=404, detail="Entrevista não encontrada")
    entrevista, candidatura, candidato, vaga = linha
    if entrevista.status != "agendada":
        raise HTTPException(
            status_code=400,
            detail="Só é possível reagendar uma entrevista que ainda está com status 'agendada'.",
        )

    dados = payload.dict(exclude_unset=True)
    participantes = dados.pop("participantes", None)
    if participantes is not None and entrevista.outlook_organizador:
        outlook_agenda.atualizar_participantes(entrevista, participantes)
    data_hora_anterior = entrevista.data_hora
    if "modalidade" in dados and dados["modalidade"] not in MODALIDADES_ENTREVISTA_VALIDAS:
        raise HTTPException(
            status_code=400,
            detail="Modalidade inválida — valores aceitos: " + ", ".join(MODALIDADES_ENTREVISTA_VALIDAS),
        )
    if "data_hora" in dados and data_entrevista_em_dia_passado(dados["data_hora"]):
        raise HTTPException(status_code=400, detail="Não é possível agendar uma entrevista em um dia passado.")
    for campo, valor in dados.items():
        setattr(entrevista, campo, valor.strip() if isinstance(valor, str) else valor)
    entrevista.atualizado_em = datetime.utcnow()
    sincronizar_outlook = outlook_agenda.precisa_sincronizar(entrevista)
    if sincronizar_outlook:
        entrevista.outlook_status = "pendente"
    registrar_auditoria(db, "reagendou entrevista", "entrevista", entrevista.id, f"Reagendou entrevista da candidatura #{candidatura.id}.", recrutador.nome)
    db.commit()
    db.refresh(entrevista)
    # Reagendamento também é parte relevante do processo seletivo. Mantemos
    # as duas datas no histórico, em vez de sobrescrever o agendamento
    # original, para que o modal conte a linha do tempo completa.
    if "data_hora" in dados and entrevista.data_hora != data_hora_anterior:
        anterior = data_hora_anterior.strftime("%d/%m/%Y às %H:%M")
        nova = entrevista.data_hora.strftime("%d/%m/%Y às %H:%M")
        registrar_historico(
            db,
            candidatura.id,
            "entrevista",
            alterado_por=recrutador.nome,
            observacao=f"Entrevista reagendada de {anterior} para {nova}.",
        )
    if sincronizar_outlook:
        background_tasks.add_task(outlook_agenda.sincronizar_entrevista, entrevista.id, recrutador.nome)
    return _montar_entrevista_out(entrevista, candidatura, candidato, vaga)


@router.put("/{entrevista_id}/status", response_model=EntrevistaOut)
def atualizar_status_entrevista(
    entrevista_id: int,
    payload: EntrevistaStatusUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("agenda_entrevistas", editar=True)),
):
    if payload.status not in STATUS_ENTREVISTA_VALIDOS:
        raise HTTPException(
            status_code=400,
            detail="Status inválido — valores aceitos: " + ", ".join(STATUS_ENTREVISTA_VALIDOS),
        )
    entrevista = db.query(Entrevista).filter(Entrevista.id == entrevista_id).with_for_update().first()
    if not entrevista:
        raise HTTPException(status_code=404, detail="Entrevista não encontrada")
    candidatura = db.query(Candidatura).filter(Candidatura.id == entrevista.candidatura_id).with_for_update().first()
    candidato = db.get(Candidato, candidatura.candidato_id)
    vaga = db.get(Vaga, candidatura.vaga_id)
    if entrevista.status != "agendada":
        raise HTTPException(status_code=400, detail="Esta entrevista já foi finalizada (não está mais 'agendada').")

    motivo_reprovacao = None
    tipo_reprovacao = None
    if payload.status == "realizada" and payload.reprovar:
        tipo_reprovacao = obter_tipo_reprovacao_valido(db, payload.tipo_reprovacao)
        if not tipo_reprovacao:
            raise HTTPException(status_code=400, detail="Selecione um tipo de reprovação válido.")
        motivo_reprovacao = (payload.motivo_reprovacao or "").strip()
        if not motivo_reprovacao:
            raise HTTPException(status_code=400, detail="Informe o motivo da reprovação.")

    entrevista.status = payload.status
    entrevista.atualizado_em = datetime.utcnow()
    if payload.anotacoes is not None:
        entrevista.anotacoes = payload.anotacoes.strip()

    if payload.status == "realizada":
        status_destino = None
        if payload.reprovar and candidatura.status == "entrevista":
            # Resultado negativo da entrevista — reprova direto, sem passar
            # pela etapa "Proposta" (mesmo motivo obrigatório do Pipeline).
            _validar_transicao_status(candidatura.status, "reprovado")
            candidatura.tipo_reprovacao = tipo_reprovacao
            candidatura.motivo_reprovacao = motivo_reprovacao
            candidatura.status = "reprovado"
            status_destino = "reprovado"
        elif payload.avancar_pipeline and candidatura.status == "entrevista":
            # Avanço explícito; quando False, a candidatura permanece em
            # Entrevista e aceita um novo agendamento para a próxima fase.
            _validar_transicao_status(candidatura.status, "proposta")
            candidatura.status = "proposta"
            status_destino = "proposta"

        db.commit()
        descricao_realizada = (
            "Entrevista realizada em "
            + entrevista.data_hora.strftime("%d/%m/%Y às %H:%M")
            + " com "
            + entrevista.entrevistador
            + "."
        )
        if entrevista.anotacoes:
            descricao_realizada += "\n" + entrevista.anotacoes
        registrar_historico(
            db,
            candidatura.id,
            "entrevista",
            alterado_por=recrutador.nome,
            observacao=descricao_realizada,
        )
        if status_destino:
            registrar_historico(
                db,
                candidatura.id,
                status_destino,
                alterado_por=recrutador.nome,
                observacao=(
                    f"Tipo de reprovação: {tipo_reprovacao}.\nJustificativa: {motivo_reprovacao}"
                    if status_destino == "reprovado" else None
                ),
            )
    elif payload.status in {"cancelada", "nao_compareceu"} and candidatura.status == "entrevista":
        # Devolve para "Analisados" só quando o candidato ainda está na etapa
        # Entrevista — se ele já foi movido por outro caminho, não mexe.
        candidatura.status = "analisados"
        db.commit()
        data_formatada = entrevista.data_hora.strftime("%d/%m/%Y às %H:%M")
        if payload.status == "nao_compareceu":
            observacao = f"Entrevista agendada para {data_formatada} — o candidato não compareceu."
        else:
            observacao = f"Entrevista agendada para {data_formatada} foi cancelada."
        registrar_historico(db, candidatura.id, candidatura.status, alterado_por=recrutador.nome, observacao=observacao)
    else:
        db.commit()

    registrar_auditoria(db, "atualizou entrevista", "entrevista", entrevista.id, f"Alterou o status da entrevista para {payload.status.replace('_', ' ')}.", recrutador.nome)
    db.commit()
    db.refresh(entrevista)
    # Cancelada/não compareceu cancelam o evento; realizada o mantém como
    # registro (sincronizar_entrevista decide a partir do estado atual).
    if payload.status != "realizada" and outlook_agenda.precisa_sincronizar(entrevista):
        background_tasks.add_task(outlook_agenda.sincronizar_entrevista, entrevista.id, recrutador.nome)
    return _montar_entrevista_out(entrevista, candidatura, candidato, vaga)


@router.post("/{entrevista_id}/outlook/sincronizar", response_model=EntrevistaOut)
def sincronizar_entrevista_outlook(
    entrevista_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("agenda_entrevistas", editar=True)),
):
    """Botão "Tentar novamente"/"Enviar para o Outlook" da Agenda. Uma
    entrevista que nunca foi enviada passa a ter o recrutador atual como
    organizador e a lista padrão de participantes."""
    if not outlook_agenda.integracao_habilitada():
        raise HTTPException(status_code=400, detail="A integração com o Outlook não está habilitada.")
    linha = _buscar_com_join(db, entrevista_id)
    if not linha:
        raise HTTPException(status_code=404, detail="Entrevista não encontrada")
    entrevista, candidatura, candidato, vaga = linha
    if entrevista.status != "agendada":
        raise HTTPException(status_code=400, detail="Só é possível enviar ao Outlook uma entrevista ainda agendada.")
    if entrevista.outlook_organizador:
        entrevista.outlook_status = "pendente"
        entrevista.outlook_erro = None
        agendar = True
    else:
        agendar = outlook_agenda.preparar_envio(db, entrevista, recrutador, True, None)
    db.commit()
    db.refresh(entrevista)
    if agendar:
        background_tasks.add_task(outlook_agenda.sincronizar_entrevista, entrevista.id, recrutador.nome)
    return _montar_entrevista_out(entrevista, candidatura, candidato, vaga)
