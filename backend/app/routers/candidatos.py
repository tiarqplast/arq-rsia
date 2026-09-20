import os
import uuid
from datetime import datetime
from typing import Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import CURRICULO_EXTENSOES_PERMITIDAS, CURRICULO_TAMANHO_MAXIMO, CURRICULOS_DIR
from ..database import get_db
from ..models import Candidato, Candidatura, CandidaturaHistorico, Recrutador, Vaga
from ..schemas import (
    CandidatoAuthResponse,
    CandidatoBancoOut,
    CandidatoLogin,
    CandidatoOut,
    CandidaturaHistoricoOut,
    ProcessoSeletivoOut,
)
from ..security import criar_token_candidato, exigir_permissao, get_candidato_atual, get_recrutador_atual, verificar_senha
from .candidaturas import registrar_historico
from .vagas import STATUS_PUBLICO_PADRAO

router = APIRouter(prefix="/api/candidatos", tags=["candidatos"])


def _registrar_candidatura_se_pedido(db: Session, candidato: Candidato, vaga_id: Optional[int]) -> Tuple[bool, bool]:
    """Retorna (candidatura_registrada, ja_candidatado)."""
    if not vaga_id:
        return False, False

    vaga = db.get(Vaga, vaga_id)
    if not vaga or vaga.status != STATUS_PUBLICO_PADRAO:
        raise HTTPException(status_code=400, detail="Vaga inválida ou não está mais aberta")

    existente = (
        db.query(Candidatura)
        .filter(Candidatura.candidato_id == candidato.id, Candidatura.vaga_id == vaga_id)
        .first()
    )
    if existente:
        return False, True

    candidatura = Candidatura(candidato_id=candidato.id, vaga_id=vaga_id)
    db.add(candidatura)
    db.commit()
    db.refresh(candidatura)
    registrar_historico(db, candidatura.id, candidatura.status)
    return True, False


def _salvar_curriculo(candidato: Candidato, arquivo: UploadFile, db: Session) -> bool:
    """Retorna True se o currículo foi de fato salvo. Levanta HTTPException
    para os casos "o candidato claramente errou" (formato/tamanho); para o
    caso raro de um arquivo com nome válido mas conteúdo vazio, não bloqueia
    a candidatura (o candidato não deve ficar sem poder se candidatar por
    causa disso) — só registra no log e sinaliza False para o chamador."""
    nome_original = arquivo.filename or "curriculo"
    ext = os.path.splitext(nome_original)[1].lower()
    print(f"[candidatos] recebendo curriculo: filename={nome_original!r} content_type={arquivo.content_type!r}")
    if ext not in CURRICULO_EXTENSOES_PERMITIDAS:
        raise HTTPException(
            status_code=400,
            detail="Formato de currículo não aceito — envie um arquivo PDF, DOC ou DOCX.",
        )

    conteudo = arquivo.file.read()
    print(f"[candidatos] curriculo lido: {len(conteudo)} bytes")
    if len(conteudo) > CURRICULO_TAMANHO_MAXIMO:
        raise HTTPException(status_code=400, detail="O currículo deve ter no máximo 5 MB.")
    if not conteudo:
        print(f"[candidatos] AVISO: curriculo '{nome_original}' chegou com 0 bytes — não foi salvo (candidato {candidato.id})")
        return False

    nome_salvo = f"{uuid.uuid4().hex}{ext}"
    caminho = os.path.join(CURRICULOS_DIR, nome_salvo)
    with open(caminho, "wb") as f:
        f.write(conteudo)

    antigo = candidato.curriculo_arquivo
    candidato.curriculo_arquivo = nome_salvo
    candidato.curriculo_nome_original = nome_original
    db.commit()

    if antigo:
        caminho_antigo = os.path.join(CURRICULOS_DIR, antigo)
        if os.path.exists(caminho_antigo):
            os.remove(caminho_antigo)

    return True


@router.post("/cadastro", response_model=CandidatoAuthResponse, status_code=201)
def cadastro(
    nome: str = Form(...),
    email: str = Form(...),
    cpf: str = Form(...),
    genero: Optional[str] = Form(None),
    pais: Optional[str] = Form(None),
    nascimento: Optional[str] = Form(None),
    telefone: Optional[str] = Form(None),
    cep: Optional[str] = Form(None),
    estado: Optional[str] = Form(None),
    cidade: Optional[str] = Form(None),
    estado_civil: Optional[str] = Form(None),
    formacao: Optional[str] = Form(None),
    ultimo_cargo: Optional[str] = Form(None),
    consentimento_privacidade: bool = Form(False),
    vaga_id: Optional[int] = Form(None),
    curriculo: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
    if not consentimento_privacidade:
        raise HTTPException(status_code=400, detail="É necessário aceitar a Política de Privacidade para enviar a candidatura.")
    # Sem login/senha: identifica o candidato pelo e-mail OU CPF já cadastrados
    # e reaproveita o registro (atualizando os dados e o currículo enviados)
    # em vez de bloquear uma segunda candidatura com 409 — a mesma pessoa pode
    # querer se candidatar a outra vaga, ou reenviar um currículo atualizado.
    candidato = (
        db.query(Candidato)
        .filter(or_(Candidato.email == email, Candidato.cpf == cpf))
        .first()
    )

    try:
        if candidato:
            candidato.nome = nome
            candidato.email = email
            candidato.cpf = cpf
            candidato.genero = genero
            candidato.pais = pais
            candidato.nascimento = nascimento
            candidato.telefone = telefone
            candidato.cep = cep
            candidato.estado = estado
            candidato.cidade = cidade
            candidato.estado_civil = estado_civil
            candidato.formacao = formacao
            candidato.ultimo_cargo = ultimo_cargo
            candidato.consentimento_privacidade_em = datetime.utcnow()
            candidato.consentimento_privacidade_versao = "2026-09"
            db.commit()
        else:
            candidato = Candidato(
                nome=nome,
                email=email,
                cpf=cpf,
                genero=genero,
                pais=pais,
                nascimento=nascimento,
                telefone=telefone,
                cep=cep,
                estado=estado,
                cidade=cidade,
                estado_civil=estado_civil,
                formacao=formacao,
                ultimo_cargo=ultimo_cargo,
                consentimento_privacidade_em=datetime.utcnow(),
                consentimento_privacidade_versao="2026-09",
            )
            db.add(candidato)
            db.commit()
            db.refresh(candidato)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Este e-mail ou CPF já está associado a outro cadastro — confira os dados informados.",
        )

    curriculo_recebido = None
    if curriculo is not None and curriculo.filename:
        curriculo_recebido = _salvar_curriculo(candidato, curriculo, db)
    else:
        print(f"[candidatos] cadastro sem currículo anexado (candidato {candidato.id}) — curriculo={curriculo!r}")

    registrada, ja_existia = _registrar_candidatura_se_pedido(db, candidato, vaga_id)
    return CandidatoAuthResponse(
        nome=candidato.nome,
        candidatura_registrada=registrada,
        ja_candidatado=ja_existia,
        curriculo_recebido=curriculo_recebido,
    )


@router.post("/login", response_model=CandidatoAuthResponse)
def login(payload: CandidatoLogin, db: Session = Depends(get_db)):
    candidato = (
        db.query(Candidato)
        .filter(or_(Candidato.email == payload.identificador, Candidato.cpf == payload.identificador))
        .first()
    )
    if not candidato or not verificar_senha(payload.senha, candidato.senha_hash):
        raise HTTPException(status_code=401, detail="E-mail/CPF ou senha inválidos")

    registrada, ja_existia = _registrar_candidatura_se_pedido(db, candidato, payload.vaga_id)
    token = criar_token_candidato(candidato)
    return CandidatoAuthResponse(
        access_token=token, nome=candidato.nome, candidatura_registrada=registrada, ja_candidatado=ja_existia
    )


@router.get("/me", response_model=CandidatoOut)
def me(candidato: Candidato = Depends(get_candidato_atual)):
    return candidato


def _processos_por_candidato(db: Session, candidato_ids: Optional[list] = None) -> dict:
    """Monta, por candidato, a lista de processos seletivos (um por vaga à
    qual se candidatou) com o histórico completo de mudança de etapa de
    cada um (data/hora + quem alterou)."""
    query = db.query(Candidatura, Vaga).join(Vaga, Candidatura.vaga_id == Vaga.id)
    if candidato_ids is not None:
        query = query.filter(Candidatura.candidato_id.in_(candidato_ids))
    candidaturas = query.order_by(Candidatura.id).all()

    candidatura_ids = [candidatura.id for candidatura, _ in candidaturas]
    historico_por_candidatura: dict = {}
    if candidatura_ids:
        historico_rows = (
            db.query(CandidaturaHistorico)
            .filter(CandidaturaHistorico.candidatura_id.in_(candidatura_ids))
            .order_by(CandidaturaHistorico.alterado_em)
            .all()
        )
        for h in historico_rows:
            historico_por_candidatura.setdefault(h.candidatura_id, []).append(
                CandidaturaHistoricoOut(status=h.status, alterado_em=h.alterado_em, alterado_por=h.alterado_por, observacao=h.observacao)
            )

    resultado: dict = {}
    for candidatura, vaga in candidaturas:
        resultado.setdefault(candidatura.candidato_id, []).append(
            ProcessoSeletivoOut(
                candidatura_id=candidatura.id,
                vaga_id=vaga.id,
                vaga_titulo=vaga.titulo,
                vaga_area=vaga.area,
                status_atual=candidatura.status,
                historico=historico_por_candidatura.get(candidatura.id, []),
                analise_aderencia_veredito=candidatura.analise_aderencia_veredito,
                motivo_reprovacao=candidatura.motivo_reprovacao,
                observacao_analise=candidatura.observacao_analise,
            )
        )
    return resultado


def _montar_candidato_banco(candidato: Candidato, processos: list) -> CandidatoBancoOut:
    return CandidatoBancoOut(
        id=candidato.id,
        nome=candidato.nome,
        telefone=candidato.telefone,
        email=candidato.email,
        cpf=candidato.cpf,
        genero=candidato.genero,
        pais=candidato.pais,
        nascimento=candidato.nascimento,
        cep=candidato.cep,
        estado=candidato.estado,
        cidade=candidato.cidade,
        estado_civil=candidato.estado_civil,
        formacao=candidato.formacao,
        ultimo_cargo=candidato.ultimo_cargo,
        criado_em=candidato.criado_em,
        tem_curriculo=bool(candidato.curriculo_arquivo),
        curriculo_nome_original=candidato.curriculo_nome_original,
        processos=processos,
    )


@router.get("", response_model=list[CandidatoBancoOut])
def listar_banco_talentos(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("banco_talentos")),
):
    """Banco de talentos: todo candidato que já se cadastrou pelo site,
    com os processos seletivos aos quais concorreu."""
    candidatos = db.query(Candidato).order_by(Candidato.id.desc()).all()
    processos_por_candidato = _processos_por_candidato(db)
    return [_montar_candidato_banco(c, processos_por_candidato.get(c.id, [])) for c in candidatos]


@router.get("/contagem-por-area")
def contagem_candidatos_por_area(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("banco_talentos")),
):
    """Quantos candidatos distintos do Banco de Talentos já se candidataram a
    alguma vaga de cada área — usado no atalho "Ver candidatos desta área" ao
    cadastrar uma vaga nova. Precisa vir antes de /{candidato_id} na ordem das
    rotas, senão "contagem-por-area" seria capturado por esse path param."""
    linhas = (
        db.query(Vaga.area, func.count(func.distinct(Candidatura.candidato_id)))
        .join(Candidatura, Candidatura.vaga_id == Vaga.id)
        .group_by(Vaga.area)
        .all()
    )
    return [{"area": area, "total": total} for area, total in linhas]


@router.get("/{candidato_id}", response_model=CandidatoBancoOut)
def obter_candidato_banco(
    candidato_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("banco_talentos")),
):
    """Dados completos de um único candidato — usado pelo modal de detalhe
    (Banco de Talentos e cartões do Pipeline de Contratações)."""
    candidato = db.get(Candidato, candidato_id)
    if not candidato:
        raise HTTPException(status_code=404, detail="Candidato não encontrado")
    processos = _processos_por_candidato(db, [candidato_id]).get(candidato_id, [])
    return _montar_candidato_banco(candidato, processos)


@router.get("/{candidato_id}/curriculo")
def baixar_curriculo(
    candidato_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("banco_talentos")),
):
    candidato = db.get(Candidato, candidato_id)
    if not candidato or not candidato.curriculo_arquivo:
        raise HTTPException(status_code=404, detail="Este candidato não anexou currículo")

    caminho = os.path.join(CURRICULOS_DIR, candidato.curriculo_arquivo)
    if not os.path.exists(caminho):
        raise HTTPException(status_code=404, detail="Arquivo do currículo não encontrado")

    return FileResponse(
        caminho,
        filename=candidato.curriculo_nome_original or "curriculo",
        media_type="application/octet-stream",
    )
