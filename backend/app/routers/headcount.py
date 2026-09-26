from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..auditoria import registrar_auditoria
from ..database import get_db
from ..models import HeadcountNo, HeadcountOrganograma, Recrutador
from ..schemas import (
    HeadcountBuscaOut,
    HeadcountColaboradorComCargoCreate,
    HeadcountNoCreate,
    HeadcountNoOut,
    HeadcountNoUpdate,
    HeadcountOrganogramaCreate,
    HeadcountOrganogramaOut,
    HeadcountOrganogramaUpdate,
)
from ..security import exigir_permissao

router = APIRouter(prefix="/api/headcount", tags=["headcount"])

UNIDADES = {"ARQ1", "ARQ2"}
TIPOS = {"unidade", "departamento", "setor", "cargo", "colaborador"}
CORES_CARD = {"branco", "azul", "azul_claro", "verde"}


def _organograma(db: Session, organograma_id: int) -> HeadcountOrganograma:
    item = db.get(HeadcountOrganograma, organograma_id)
    if not item:
        raise HTTPException(status_code=404, detail="Organograma não encontrado")
    return item


def _validar_unidade(unidade: str | None) -> str:
    unidade = (unidade or "").strip().upper()
    if unidade not in UNIDADES:
        raise HTTPException(status_code=400, detail="Unidade inválida — use ARQ1 ou ARQ2")
    return unidade


def _validar_parent(db: Session, organograma_id: int, tipo: str, parent_id: int | None, no_id: int | None = None):
    if parent_id is None:
        if tipo == "unidade": return None
        raise HTTPException(status_code=400, detail="O cadastro precisa estar vinculado a uma unidade ou nível superior")
    parent = db.get(HeadcountNo, parent_id)
    if not parent or parent.organograma_id != organograma_id:
        raise HTTPException(status_code=400, detail="O vínculo deve pertencer ao mesmo organograma")
    if parent.tipo == "colaborador":
        raise HTTPException(status_code=400, detail="Um colaborador não pode possuir subordinados")
    permitidos = {
        "unidade": {"departamento", "cargo"},
        "departamento": {"unidade", "departamento", "setor"},
        "setor": {"unidade", "departamento", "setor"},
        "cargo": {"unidade", "departamento", "setor", "cargo"},
        "colaborador": {"cargo"},
    }
    if parent.tipo not in permitidos[tipo]:
        raise HTTPException(status_code=400, detail="Vínculo incompatível com o tipo de cadastro")
    atual = parent
    while atual:
        if no_id is not None and atual.id == no_id:
            raise HTTPException(status_code=400, detail="O vínculo criaria um ciclo no organograma")
        atual = db.get(HeadcountNo, atual.parent_id) if atual.parent_id else None
    return parent


def _rotacionar_unidade_se_necessario(db: Session, item: HeadcountNo, parent_id: int | None):
    """Abre a cadeia atual quando uma unidade é vinculada a um descendente.

    Ex.: ARQ1 > Departamento > Cargo passa a Departamento > Cargo > ARQ1,
    evitando o ciclo sem descartar os vínculos intermediários.
    """
    if item.tipo != "unidade" or parent_id is None:
        return None
    parent = db.get(HeadcountNo, parent_id)
    if not parent or parent.organograma_id != item.organograma_id or parent.tipo not in {"departamento", "cargo"}:
        return None
    atual, filho_direto = parent, None
    while atual:
        if atual.id == item.id:
            if not filho_direto:
                return None
            if item.parent_id is not None:
                _validar_parent(db, item.organograma_id, filho_direto.tipo, item.parent_id, filho_direto.id)
            filho_direto.parent_id = item.parent_id
            filho_direto.atualizado_em = datetime.utcnow()
            return filho_direto
        filho_direto = atual
        atual = db.get(HeadcountNo, atual.parent_id) if atual.parent_id else None
    return None


def _normalizar_no(dados: dict):
    dados["nome"] = (dados.get("nome") or "").strip()
    if not dados["nome"]:
        raise HTTPException(status_code=400, detail="Informe o nome")
    for campo in ("email", "matricula", "observacoes"):
        if campo in dados and dados[campo] is not None:
            dados[campo] = dados[campo].strip() or None
    dados["cor"] = (dados.get("cor") or "branco").strip().lower()
    if dados["cor"] not in CORES_CARD:
        raise HTTPException(status_code=400, detail="Cor do card inválida")
    dados["posicao_x"] = max(0, min(float(dados.get("posicao_x", 40)), 4800))
    dados["posicao_y"] = max(0, min(float(dados.get("posicao_y", 40)), 2800))


@router.get("/organogramas", response_model=list[HeadcountOrganogramaOut])
def listar_organogramas(db: Session = Depends(get_db), _=Depends(exigir_permissao("headcount"))):
    itens = db.query(HeadcountOrganograma).order_by(HeadcountOrganograma.nome).all()
    contagens = dict(db.query(HeadcountNo.organograma_id, func.count(HeadcountNo.id)).group_by(HeadcountNo.organograma_id).all())
    colaboradores = dict(db.query(HeadcountNo.organograma_id, func.count(HeadcountNo.id)).filter(HeadcountNo.tipo == "colaborador").group_by(HeadcountNo.organograma_id).all())
    for item in itens:
        item.total_nos = contagens.get(item.id, 0)
        item.total_colaboradores = colaboradores.get(item.id, 0)
    return itens


@router.post("/organogramas", response_model=HeadcountOrganogramaOut, status_code=201)
def criar_organograma(payload: HeadcountOrganogramaCreate, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    nome = payload.nome.strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome do organograma")
    item = HeadcountOrganograma(nome=nome, unidade="TODAS", descricao=(payload.descricao or "").strip() or None)
    db.add(item); db.flush()
    registrar_auditoria(db, "criou", "organograma", item.id, f'Criou o organograma "{item.nome}".', recrutador.nome)
    db.commit(); db.refresh(item)
    item.total_nos = 0; item.total_colaboradores = 0
    return item


@router.put("/organogramas/{organograma_id}", response_model=HeadcountOrganogramaOut)
def atualizar_organograma(organograma_id: int, payload: HeadcountOrganogramaUpdate, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    item = _organograma(db, organograma_id)
    dados = payload.model_dump(exclude_unset=True)
    if "nome" in dados:
        dados["nome"] = (dados["nome"] or "").strip()
        if not dados["nome"]: raise HTTPException(status_code=400, detail="Informe o nome do organograma")
    dados.pop("unidade", None)
    if "descricao" in dados: dados["descricao"] = (dados["descricao"] or "").strip() or None
    for campo, valor in dados.items(): setattr(item, campo, valor)
    item.atualizado_em = datetime.utcnow()
    registrar_auditoria(db, "atualizou", "organograma", item.id, f'Atualizou o organograma "{item.nome}".', recrutador.nome)
    db.commit(); db.refresh(item)
    item.total_nos = db.query(HeadcountNo).filter_by(organograma_id=item.id).count()
    item.total_colaboradores = db.query(HeadcountNo).filter_by(organograma_id=item.id, tipo="colaborador").count()
    return item


@router.delete("/organogramas/{organograma_id}", status_code=204)
def excluir_organograma(organograma_id: int, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    item = _organograma(db, organograma_id)
    nome = item.nome
    db.query(HeadcountNo).filter_by(organograma_id=item.id).delete(synchronize_session=False)
    db.delete(item)
    registrar_auditoria(db, "excluiu", "organograma", organograma_id, f'Excluiu o organograma "{nome}".', recrutador.nome)
    db.commit()


@router.get("/organogramas/{organograma_id}/nos", response_model=list[HeadcountNoOut])
def listar_nos(organograma_id: int, db: Session = Depends(get_db), _=Depends(exigir_permissao("headcount"))):
    _organograma(db, organograma_id)
    return db.query(HeadcountNo).filter_by(organograma_id=organograma_id).order_by(HeadcountNo.id).all()


@router.post("/organogramas/{organograma_id}/nos", response_model=HeadcountNoOut, status_code=201)
def criar_no(organograma_id: int, payload: HeadcountNoCreate, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    _organograma(db, organograma_id)
    dados = payload.model_dump()
    tipo = dados.get("tipo", "").strip().lower()
    if tipo not in TIPOS: raise HTTPException(status_code=400, detail="Tipo de cadastro inválido")
    dados["tipo"] = tipo
    _normalizar_no(dados)
    if tipo == "unidade":
        dados["nome"] = _validar_unidade(dados["nome"])
        if db.query(HeadcountNo).filter_by(organograma_id=organograma_id, tipo="unidade", nome=dados["nome"]).first():
            raise HTTPException(status_code=409, detail=f'A unidade {dados["nome"]} já foi adicionada a este organograma')
    _validar_parent(db, organograma_id, tipo, dados.get("parent_id"))
    if tipo != "colaborador": dados["email"] = dados["matricula"] = None
    item = HeadcountNo(organograma_id=organograma_id, **dados)
    db.add(item); db.flush()
    registrar_auditoria(db, "criou", "headcount", item.id, f'Cadastrou {tipo} "{item.nome}" no organograma.', recrutador.nome)
    db.commit(); db.refresh(item)
    return item


@router.post("/organogramas/{organograma_id}/colaboradores", response_model=HeadcountNoOut, status_code=201)
def criar_colaborador_com_cargo(organograma_id: int, payload: HeadcountColaboradorComCargoCreate, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    _organograma(db, organograma_id)
    nome = (payload.nome or "").strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome do colaborador")
    if payload.cargo_id and payload.novo_cargo_nome:
        raise HTTPException(status_code=400, detail="Selecione um cargo existente ou crie um novo")

    cargo = db.get(HeadcountNo, payload.cargo_id) if payload.cargo_id else None
    if payload.cargo_id and (not cargo or cargo.organograma_id != organograma_id or cargo.tipo != "cargo"):
        raise HTTPException(status_code=400, detail="Selecione um cargo válido deste organograma")
    if not cargo:
        cargo_nome = (payload.novo_cargo_nome or "").strip()
        if not cargo_nome:
            raise HTTPException(status_code=400, detail="Informe o novo cargo")
        _validar_parent(db, organograma_id, "cargo", payload.novo_cargo_parent_id)
        cargo = HeadcountNo(
            organograma_id=organograma_id,
            parent_id=payload.novo_cargo_parent_id,
            tipo="cargo",
            nome=cargo_nome,
            cor="branco",
            posicao_x=max(0, min(float(payload.cargo_posicao_x), 4800)),
            posicao_y=max(0, min(float(payload.cargo_posicao_y), 2800)),
        )
        db.add(cargo); db.flush()
        registrar_auditoria(db, "criou", "headcount", cargo.id, f'Cadastrou cargo "{cargo.nome}" junto com o colaborador.', recrutador.nome)

    colaborador = HeadcountNo(
        organograma_id=organograma_id,
        parent_id=cargo.id,
        tipo="colaborador",
        nome=nome,
        email=(payload.email or "").strip() or None,
        matricula=(payload.matricula or "").strip() or None,
        observacoes=(payload.observacoes or "").strip() or None,
        cor="branco",
        posicao_x=cargo.posicao_x,
        posicao_y=cargo.posicao_y,
    )
    db.add(colaborador); db.flush()
    registrar_auditoria(db, "criou", "headcount", colaborador.id, f'Cadastrou colaborador "{colaborador.nome}" no cargo "{cargo.nome}".', recrutador.nome)
    db.commit(); db.refresh(colaborador)
    return colaborador


@router.put("/nos/{no_id}", response_model=HeadcountNoOut)
def atualizar_no(no_id: int, payload: HeadcountNoUpdate, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    item = db.get(HeadcountNo, no_id)
    if not item: raise HTTPException(status_code=404, detail="Cadastro não encontrado")
    dados = payload.model_dump(exclude_unset=True)
    if "parent_id" in dados:
        _rotacionar_unidade_se_necessario(db, item, dados["parent_id"])
        _validar_parent(db, item.organograma_id, item.tipo, dados["parent_id"], item.id)
    if "nome" in dados:
        dados["nome"] = (dados["nome"] or "").strip()
        if not dados["nome"]: raise HTTPException(status_code=400, detail="Informe o nome")
        if item.tipo == "unidade":
            dados["nome"] = _validar_unidade(dados["nome"])
            duplicada = db.query(HeadcountNo).filter(HeadcountNo.organograma_id == item.organograma_id, HeadcountNo.tipo == "unidade", HeadcountNo.nome == dados["nome"], HeadcountNo.id != item.id).first()
            if duplicada: raise HTTPException(status_code=409, detail=f'A unidade {dados["nome"]} já foi adicionada a este organograma')
    if "cor" in dados:
        dados["cor"] = (dados["cor"] or "").strip().lower()
        if dados["cor"] not in CORES_CARD: raise HTTPException(status_code=400, detail="Cor do card inválida")
    for campo in ("email", "matricula", "observacoes"):
        if campo in dados and dados[campo] is not None: dados[campo] = dados[campo].strip() or None
    for campo in ("posicao_x", "posicao_y"):
        if campo in dados:
            if dados[campo] is None:
                raise HTTPException(status_code=400, detail="A posição do cadastro é inválida")
            dados[campo] = max(0, min(float(dados[campo]), 4800 if campo == "posicao_x" else 2800))
    for campo, valor in dados.items(): setattr(item, campo, valor)
    item.atualizado_em = datetime.utcnow()
    registrar_auditoria(db, "atualizou", "headcount", item.id, f'Atualizou {item.tipo} "{item.nome}".', recrutador.nome)
    db.commit(); db.refresh(item)
    return item


@router.delete("/nos/{no_id}", status_code=204)
def excluir_no(no_id: int, db: Session = Depends(get_db), recrutador: Recrutador = Depends(exigir_permissao("headcount", editar=True))):
    item = db.get(HeadcountNo, no_id)
    if not item: raise HTTPException(status_code=404, detail="Cadastro não encontrado")
    if db.query(HeadcountNo).filter(HeadcountNo.parent_id == item.id).count():
        raise HTTPException(status_code=400, detail="Desvincule ou exclua os itens subordinados antes de excluir este cadastro")
    nome, tipo = item.nome, item.tipo
    db.delete(item)
    registrar_auditoria(db, "excluiu", "headcount", no_id, f'Excluiu {tipo} "{nome}" do organograma.', recrutador.nome)
    db.commit()


@router.get("/colaboradores/busca", response_model=list[HeadcountBuscaOut])
def buscar_colaboradores(q: str = Query(min_length=2, max_length=100), db: Session = Depends(get_db), _=Depends(exigir_permissao("headcount"))):
    consulta = q.strip().lower()
    if len(consulta) < 2:
        raise HTTPException(status_code=400, detail="Informe ao menos dois caracteres para buscar")
    termo = f"%{consulta}%"
    linhas = (db.query(HeadcountNo, HeadcountOrganograma)
        .join(HeadcountOrganograma, HeadcountOrganograma.id == HeadcountNo.organograma_id)
        .filter(HeadcountNo.tipo == "colaborador", or_(func.lower(HeadcountNo.nome).like(termo), func.lower(func.coalesce(HeadcountNo.email, "")).like(termo), func.lower(func.coalesce(HeadcountNo.matricula, "")).like(termo)))
        .order_by(HeadcountNo.nome).limit(30).all())
    resultado = []
    for no, org in linhas:
        caminho, atual, vistos, unidade = [], no, set(), None
        while atual.parent_id and atual.parent_id not in vistos:
            vistos.add(atual.parent_id); atual = db.get(HeadcountNo, atual.parent_id)
            if not atual: break
            if atual.tipo == "unidade": unidade = atual.nome
            else: caminho.append(atual.nome)
        dados = {campo: getattr(no, campo) for campo in HeadcountNoOut.model_fields}
        resultado.append(HeadcountBuscaOut(**dados, organograma_nome=org.nome, unidade=unidade or (org.unidade if org.unidade in UNIDADES else "Não definida"), caminho=list(reversed(caminho))))
    return resultado
