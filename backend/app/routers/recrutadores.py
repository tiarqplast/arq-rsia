import json
import re
import unicodedata

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..auditoria import registrar_auditoria
from ..database import get_db
from ..models import AuditoriaEvento, PerfilAcesso, Recrutador
from ..schemas import PerfilAcessoCreate, PerfilAcessoOut, PerfilAcessoUpdate, RecrutadorCreate, RecrutadorOut, RecrutadorUpdate
from ..security import get_admin_atual, hash_senha

router = APIRouter(prefix="/api/recrutadores", tags=["recrutadores"])
perfis_router = APIRouter(prefix="/api/recrutadores/perfis-acesso", tags=["perfis-acesso"])

TELAS_PERMISSOES = {"dashboard", "headcount", "vagas", "perfis_vaga", "pipeline", "banco_talentos", "agenda_entrevistas", "talent_iaap"}
NIVEIS_PERMISSAO = {"nenhum", "visualizar", "editar"}


def _serializar_perfil(perfil: PerfilAcesso) -> dict:
    return {"id": perfil.id, "codigo": perfil.codigo, "nome": perfil.nome, "permissoes": json.loads(perfil.permissoes), "criado_em": perfil.criado_em}


_ROTULOS_TELAS = {
    "dashboard": "Dashboard", "headcount": "Headcount", "vagas": "Cadastro de vagas e vagas cadastradas",
    "perfis_vaga": "Cadastro de perfis de vaga", "pipeline": "Pipeline de contratações",
    "banco_talentos": "Banco de talentos", "agenda_entrevistas": "Agenda de entrevistas",
    "talent_iaap": "Talent IAAP",
}


def _resumo_permissoes(permissoes: dict) -> str:
    com_acesso = [f"{_ROTULOS_TELAS.get(t, t)}: {n}" for t, n in sorted(permissoes.items()) if n != "nenhum"]
    return "; ".join(com_acesso) or "nenhuma tela"


def _mudancas_permissoes(antes: dict, depois: dict) -> list[str]:
    return [
        f"{_ROTULOS_TELAS.get(t, t)}: {antes.get(t, 'nenhum')} → {depois.get(t, 'nenhum')}"
        for t in sorted(set(antes) | set(depois))
        if antes.get(t, "nenhum") != depois.get(t, "nenhum")
    ]


def _validar_perfil(db: Session, codigo: str):
    if not db.query(PerfilAcesso).filter(PerfilAcesso.codigo == codigo).first():
        raise HTTPException(status_code=400, detail="Perfil inválido ou inexistente")


def _validar_permissoes(permissoes: dict) -> dict:
    resultado = {tela: "nenhum" for tela in TELAS_PERMISSOES}
    for tela, nivel in permissoes.items():
        if tela not in TELAS_PERMISSOES or nivel not in NIVEIS_PERMISSAO:
            raise HTTPException(status_code=400, detail="Permissões inválidas")
        resultado[tela] = nivel
    return resultado


def _aplicar_permissoes_minimas(codigo: str, permissoes: dict) -> dict:
    if codigo == "recrutador" and permissoes.get("agenda_entrevistas") == "nenhum":
        permissoes["agenda_entrevistas"] = "visualizar"
    if codigo == "recrutador" and permissoes.get("headcount") == "nenhum":
        permissoes["headcount"] = "editar"
    return permissoes


def _codigo_perfil(nome: str) -> str:
    normalizado = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", normalizado).strip("_")


def _admins_ativos_restantes(db: Session, ignorar_id: int) -> int:
    return (
        db.query(Recrutador)
        .filter(Recrutador.perfil == "admin", Recrutador.ativo.is_(True), Recrutador.id != ignorar_id)
        .count()
    )


_ROTULOS_CAMPOS = {"nome": "nome", "email": "e-mail", "login": "login AD", "perfil": "perfil"}


def _descrever_mudanca(campo: str, anterior, novo) -> str:
    if campo == "ativo":
        return "conta ativada" if novo else "conta desativada"
    return f'{_ROTULOS_CAMPOS.get(campo, campo)}: "{anterior or "nenhum"}" → "{novo or "nenhum"}"'


@router.get("", response_model=list[RecrutadorOut])
def listar_recrutadores(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    ultimos_logins = dict(
        db.query(AuditoriaEvento.entidade_id, func.max(AuditoriaEvento.criado_em))
        .filter(AuditoriaEvento.acao == "login realizado", AuditoriaEvento.entidade == "sessao")
        .group_by(AuditoriaEvento.entidade_id)
        .all()
    )
    recrutadores = db.query(Recrutador).order_by(Recrutador.id).all()
    return [
        RecrutadorOut.model_validate(r).model_copy(update={"ultimo_acesso": ultimos_logins.get(r.id)})
        for r in recrutadores
    ]


@router.post("", response_model=RecrutadorOut, status_code=201)
def criar_recrutador(
    payload: RecrutadorCreate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    _validar_perfil(db, payload.perfil)
    if not payload.login and not payload.senha:
        raise HTTPException(status_code=400, detail="Informe um login do AD ou uma senha local")

    filtros = [Recrutador.email == payload.email]
    if payload.login:
        filtros.append(Recrutador.login == payload.login)
    if db.query(Recrutador).filter(or_(*filtros)).first():
        raise HTTPException(status_code=409, detail="Já existe um recrutador com esse e-mail ou login")

    recrutador = Recrutador(
        nome=payload.nome,
        email=payload.email,
        login=payload.login,
        senha_hash=hash_senha(payload.senha) if payload.senha else None,
        perfil=payload.perfil,
        ativo=True,
    )
    db.add(recrutador)
    db.flush()
    registrar_auditoria(
        db, "criou usuário", "usuario", recrutador.id,
        f'Criou o usuário #{recrutador.id} "{recrutador.nome}" ({recrutador.email}; '
        f'login AD: {recrutador.login or "nenhum"}; perfil: {recrutador.perfil}; '
        f'senha local: {"definida" if recrutador.senha_hash else "não"}).',
        admin.nome,
    )
    db.commit()
    db.refresh(recrutador)
    return recrutador


@router.put("/{recrutador_id}", response_model=RecrutadorOut)
def atualizar_recrutador(
    recrutador_id: int,
    payload: RecrutadorUpdate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    recrutador = db.get(Recrutador, recrutador_id)
    if not recrutador:
        raise HTTPException(status_code=404, detail="Recrutador não encontrado")

    dados = payload.dict(exclude_unset=True)
    if "perfil" in dados:
        _validar_perfil(db, dados["perfil"])
    if "email" in dados:
        dados["email"] = (dados["email"] or "").strip()
        if not dados["email"]:
            raise HTTPException(status_code=400, detail="Informe o e-mail do usuário")
    if "login" in dados:
        dados["login"] = (dados["login"] or "").strip() or None
    # Sem esta checagem o índice único do banco recusava a gravação com erro 500.
    filtros = []
    if dados.get("email"):
        filtros.append(func.lower(Recrutador.email) == dados["email"].lower())
    if dados.get("login"):
        filtros.append(func.lower(Recrutador.login) == dados["login"].lower())
    if filtros and db.query(Recrutador).filter(Recrutador.id != recrutador.id, or_(*filtros)).first():
        raise HTTPException(status_code=409, detail="Já existe outro usuário com esse e-mail ou login")

    rebaixando = dados.get("perfil") not in (None, "admin") and recrutador.perfil == "admin"
    desativando = dados.get("ativo") is False and recrutador.perfil == "admin"
    if (rebaixando or desativando) and _admins_ativos_restantes(db, recrutador.id) == 0:
        raise HTTPException(status_code=400, detail="Não é possível remover o último administrador ativo")

    senha = dados.pop("senha", None)
    mudancas = []
    for field, value in dados.items():
        anterior = getattr(recrutador, field)
        if anterior != value:
            mudancas.append(_descrever_mudanca(field, anterior, value))
        setattr(recrutador, field, value)
    if senha:
        recrutador.senha_hash = hash_senha(senha)
        mudancas.append("senha local redefinida")

    # O painel reenvia o formulário inteiro; salvar sem alterar nada não vira evento.
    if mudancas:
        registrar_auditoria(
            db, "editou usuário", "usuario", recrutador.id,
            f'Editou o usuário #{recrutador.id} "{recrutador.nome}": {"; ".join(mudancas)}.',
            admin.nome,
        )
    db.commit()
    db.refresh(recrutador)
    return recrutador


@router.delete("/{recrutador_id}", status_code=204)
def remover_recrutador(
    recrutador_id: int,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    recrutador = db.get(Recrutador, recrutador_id)
    if not recrutador:
        raise HTTPException(status_code=404, detail="Recrutador não encontrado")
    if recrutador.id == admin.id:
        raise HTTPException(status_code=400, detail="Você não pode excluir sua própria conta")
    if recrutador.perfil == "admin" and _admins_ativos_restantes(db, recrutador.id) == 0:
        raise HTTPException(status_code=400, detail="Não é possível excluir o último administrador")

    registrar_auditoria(
        db, "excluiu usuário", "usuario", recrutador.id,
        f'Excluiu o usuário #{recrutador.id} "{recrutador.nome}" ({recrutador.email}; '
        f'login AD: {recrutador.login or "nenhum"}; perfil: {recrutador.perfil}; '
        f'{"ativo" if recrutador.ativo else "inativo"}).',
        admin.nome,
    )
    db.delete(recrutador)
    db.commit()


@perfis_router.get("", response_model=list[PerfilAcessoOut])
def listar_perfis_acesso(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    return [_serializar_perfil(p) for p in db.query(PerfilAcesso).order_by(PerfilAcesso.nome).all()]


@perfis_router.post("", response_model=PerfilAcessoOut, status_code=201)
def criar_perfil_acesso(payload: PerfilAcessoCreate, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    nome = payload.nome.strip()
    codigo = _codigo_perfil(nome)
    if not codigo:
        raise HTTPException(status_code=400, detail="Informe um nome de perfil válido")
    if db.query(PerfilAcesso).filter((PerfilAcesso.codigo == codigo) | (PerfilAcesso.nome == nome)).first():
        raise HTTPException(status_code=409, detail="Já existe um perfil com esse nome")
    permissoes = _aplicar_permissoes_minimas(codigo, _validar_permissoes(payload.permissoes))
    perfil = PerfilAcesso(codigo=codigo, nome=nome, permissoes=json.dumps(permissoes))
    db.add(perfil)
    db.flush()
    registrar_auditoria(
        db, "criou perfil de acesso", "perfil_acesso", perfil.id,
        f'Criou o perfil de acesso "{nome}" (código: {codigo}). Permissões: {_resumo_permissoes(permissoes)}.',
        admin.nome,
    )
    db.commit()
    db.refresh(perfil)
    return _serializar_perfil(perfil)


@perfis_router.put("/{perfil_id}", response_model=PerfilAcessoOut)
def atualizar_perfil_acesso(perfil_id: int, payload: PerfilAcessoUpdate, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    perfil = db.get(PerfilAcesso, perfil_id)
    if not perfil:
        raise HTTPException(status_code=404, detail="Perfil não encontrado")
    if perfil.codigo == "admin":
        raise HTTPException(status_code=400, detail="O perfil Admin é fixo e não pode ser alterado")
    mudancas = []
    if payload.nome is not None:
        nome = payload.nome.strip()
        if not nome:
            raise HTTPException(status_code=400, detail="Informe um nome de perfil válido")
        if db.query(PerfilAcesso).filter(PerfilAcesso.nome == nome, PerfilAcesso.id != perfil_id).first():
            raise HTTPException(status_code=409, detail="Já existe um perfil com esse nome")
        if nome != perfil.nome:
            mudancas.append(f'nome: "{perfil.nome}" → "{nome}"')
        perfil.nome = nome
    if payload.permissoes is not None:
        permissoes = _aplicar_permissoes_minimas(perfil.codigo, _validar_permissoes(payload.permissoes))
        mudancas.extend(_mudancas_permissoes(json.loads(perfil.permissoes), permissoes))
        perfil.permissoes = json.dumps(permissoes)
    # O painel reenvia nome e permissões juntos; salvar sem alterar nada não vira evento.
    if mudancas:
        registrar_auditoria(
            db, "editou perfil de acesso", "perfil_acesso", perfil.id,
            f'Editou o perfil de acesso "{perfil.nome}": {"; ".join(mudancas)}.',
            admin.nome,
        )
    db.commit()
    db.refresh(perfil)
    return _serializar_perfil(perfil)
