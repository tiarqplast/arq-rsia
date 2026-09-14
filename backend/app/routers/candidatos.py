import os
import uuid
from typing import Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import CURRICULO_EXTENSOES_PERMITIDAS, CURRICULO_TAMANHO_MAXIMO, CURRICULOS_DIR
from ..database import get_db
from ..models import Candidato, Candidatura, Recrutador, Vaga
from ..schemas import CandidatoAuthResponse, CandidatoLogin, CandidatoOut
from ..security import criar_token_candidato, get_candidato_atual, get_recrutador_atual, verificar_senha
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

    db.add(Candidatura(candidato_id=candidato.id, vaga_id=vaga_id))
    db.commit()
    return True, False


def _salvar_curriculo(candidato: Candidato, arquivo: UploadFile, db: Session) -> None:
    nome_original = arquivo.filename or "curriculo"
    ext = os.path.splitext(nome_original)[1].lower()
    if ext not in CURRICULO_EXTENSOES_PERMITIDAS:
        raise HTTPException(
            status_code=400,
            detail="Formato de currículo não aceito — envie um arquivo PDF, DOC ou DOCX.",
        )

    conteudo = arquivo.file.read()
    if len(conteudo) > CURRICULO_TAMANHO_MAXIMO:
        raise HTTPException(status_code=400, detail="O currículo deve ter no máximo 5 MB.")
    if not conteudo:
        return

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
    vaga_id: Optional[int] = Form(None),
    curriculo: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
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

    if curriculo is not None and curriculo.filename:
        _salvar_curriculo(candidato, curriculo, db)

    registrada, ja_existia = _registrar_candidatura_se_pedido(db, candidato, vaga_id)
    return CandidatoAuthResponse(nome=candidato.nome, candidatura_registrada=registrada, ja_candidatado=ja_existia)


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


@router.get("/{candidato_id}/curriculo")
def baixar_curriculo(
    candidato_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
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
