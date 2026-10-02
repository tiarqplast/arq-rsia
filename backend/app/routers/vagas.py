from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..auditoria import registrar_auditoria
from ..avaliacao_iaap import CRITERIOS_IAAP, validar_configuracao_avaliacao
from ..cargos_aderentes import normalizar_cargos_aderentes, pontuar_aderencia_cargo
from ..models import (
    AnaliseCompatibilidadeHistorico, Candidato, CandidaturaHistorico, PerfilVaga, STATUS_VAGA_VALIDOS, Candidatura, Recrutador,
    SugestaoVagaIAAP, Vaga, gerar_codigo_vaga,
)
from ..schemas import ReaproveitamentoResultadoOut, ReaproveitarCandidaturasInput, VagaBase, VagaCloneOut, VagaCreate, VagaOut, VagaUpdate
from ..security import exigir_permissao, get_recrutador_atual, get_recrutador_opcional, permissoes_recrutador

router = APIRouter(prefix="/api", tags=["vagas"])

# "publicada" é o equivalente, no novo workflow, ao antigo status "aberta":
# a vaga fica visível para candidatos no site público.
STATUS_PUBLICO_PADRAO = "publicada"


def _validar_vaga(dados: dict, vaga_atual: Optional[Vaga] = None):
    status = dados.get("status")
    if status is not None and status not in STATUS_VAGA_VALIDOS:
        raise HTTPException(status_code=400, detail="Status inválido — valores aceitos: " + ", ".join(STATUS_VAGA_VALIDOS))

    quantidade = dados.get("quantidade")
    if quantidade is not None:
        if quantidade < 1:
            raise HTTPException(status_code=400, detail="Quantidade de vagas deve ser maior ou igual a 1")
        preenchida = vaga_atual.quantidade_preenchida if vaga_atual else 0
        if quantidade < preenchida:
            raise HTTPException(
                status_code=400,
                detail=f"Quantidade total não pode ser menor que a quantidade já preenchida ({preenchida}).",
            )

    smin, smax = dados.get("salario_minimo"), dados.get("salario_maximo")
    if smin is not None and smax is not None and smax < smin:
        raise HTTPException(status_code=400, detail="Salário máximo deve ser maior ou igual ao salário mínimo")
    validar_configuracao_avaliacao(dados, vaga_atual)


_CAMPOS_REGUA_IAAP = {
    *(f"peso_{criterio}" for criterio in CRITERIOS_IAAP),
    "nota_minima_iaap", "requisitos_eliminatorios",
}
_CAMPOS_AVALIACAO_IAAP = _CAMPOS_REGUA_IAAP | {
    "titulo", "area", "descricao", "requisitos_indispensaveis", "requisitos_desejaveis",
    "localizacao", "horario_trabalho",
}


def _herdar_avaliacao_do_perfil(dados: dict, perfil: Optional[PerfilVaga]) -> None:
    if not perfil or dados.get("pesos_iaap_personalizados"):
        return
    for campo in _CAMPOS_REGUA_IAAP:
        dados[campo] = getattr(perfil, campo)


def _contagem_candidatos_por_vaga(db: Session, vaga_ids: list[int]) -> dict[int, int]:
    if not vaga_ids:
        return {}
    linhas = (
        db.query(Candidatura.vaga_id, func.count(Candidatura.id))
        .filter(Candidatura.vaga_id.in_(vaga_ids))
        .group_by(Candidatura.vaga_id)
        .all()
    )
    return {vaga_id: total for vaga_id, total in linhas}


_STATUS_CANDIDATURA_REAPROVEITAVEIS = {
    "inscritos", "analisados_iaap", "analisados", "entrevista", "proposta",
}
_OBSERVACAO_BANCO_AUTOMATICO = "Movido automaticamente: a vaga esgotou as posições disponíveis."


def _candidatura_elegivel_para_reaproveitamento(db: Session, candidatura: Candidatura) -> bool:
    if candidatura.status in _STATUS_CANDIDATURA_REAPROVEITAVEIS:
        return True
    if candidatura.status != "banco_talentos":
        return False
    ultimo_banco = (
        db.query(CandidaturaHistorico)
        .filter(
            CandidaturaHistorico.candidatura_id == candidatura.id,
            CandidaturaHistorico.status == "banco_talentos",
        )
        .order_by(CandidaturaHistorico.alterado_em.desc())
        .first()
    )
    return bool(ultimo_banco and ultimo_banco.observacao == _OBSERVACAO_BANCO_AUTOMATICO)


def _candidaturas_reaproveitaveis(db: Session, vaga_nova: Vaga) -> list[tuple[Candidatura, Vaga, Candidato]]:
    """Lista uma candidatura recente e elegível por pessoa, sem alterar dados."""
    consulta = (
        db.query(Candidatura, Vaga, Candidato)
        .join(Vaga, Vaga.id == Candidatura.vaga_id)
        .join(Candidato, Candidato.id == Candidatura.candidato_id)
        .filter(Vaga.status == "encerrada")
    )
    if vaga_nova.vaga_origem_id is not None:
        consulta = consulta.filter(Vaga.id == vaga_nova.vaga_origem_id)
    elif vaga_nova.perfil_vaga_id:
        consulta = consulta.filter(Vaga.perfil_vaga_id == vaga_nova.perfil_vaga_id)
    else:
        return []

    candidatos_vistos: set[int] = set()
    elegiveis = []
    for candidatura_origem, vaga_origem, candidato in consulta.order_by(Vaga.atualizado_em.desc(), Candidatura.criado_em.desc()).all():
        if candidatura_origem.candidato_id in candidatos_vistos:
            continue
        candidatos_vistos.add(candidatura_origem.candidato_id)
        if _candidatura_elegivel_para_reaproveitamento(db, candidatura_origem):
            elegiveis.append((candidatura_origem, vaga_origem, candidato))
    return elegiveis


def _serializar_reaproveitaveis(db: Session, vaga: Vaga) -> list[dict]:
    return [
        {
            "candidatura_origem_id": candidatura.id,
            "candidato_id": candidato.id,
            "nome": candidato.nome,
            "email": candidato.email,
            "status_origem": candidatura.status,
            "vaga_origem_id": origem.id,
            "vaga_origem_titulo": origem.titulo,
            "vaga_origem_codigo": origem.codigo,
        }
        for candidatura, origem, candidato in _candidaturas_reaproveitaveis(db, vaga)
    ]


_NOTA_MINIMA_SUGESTAO_CARGO = 60


def _candidatos_aderentes_vaga(db: Session, vaga: Vaga) -> list[dict]:
    """Recupera talentos pelo cargo sugerido, sem executar uma nova IA.

    Esta é uma pré-seleção pelo título profissional. A análise completa dos
    requisitos só acontece depois, no Pipeline, caso o recrutador confirme.
    """
    candidatos_ja_inscritos = {
        candidato_id for (candidato_id,) in db.query(Candidatura.candidato_id).filter(
            Candidatura.vaga_id == vaga.id
        ).all()
    }
    sugestoes = []
    for candidato in db.query(Candidato).filter(Candidato.black_flag_desistente.is_(False)).all():
        if candidato.id in candidatos_ja_inscritos:
            continue
        melhor_cargo = None
        melhor_nota = 0
        cargos = normalizar_cargos_aderentes(candidato.cargos_aderentes)
        for cargo in cargos:
            nota = pontuar_aderencia_cargo(vaga.titulo, cargo)
            if nota > melhor_nota:
                melhor_cargo, melhor_nota = cargo, nota
        if melhor_nota < _NOTA_MINIMA_SUGESTAO_CARGO:
            continue
        sugestoes.append({
            "origem": "cargo_aderente",
            "candidatura_origem_id": None,
            "candidato_id": candidato.id,
            "nome": candidato.nome,
            "email": candidato.email,
            "cargo_aderente": melhor_cargo,
            "cargos_aderentes": cargos,
            "pontuacao_titulo": melhor_nota,
        })
    return sorted(sugestoes, key=lambda item: (-item["pontuacao_titulo"], item["nome"].casefold()))[:50]


def _serializar_sugestoes_publicacao(db: Session, vaga: Vaga) -> list[dict]:
    historicos = _serializar_reaproveitaveis(db, vaga)
    vistos = set()
    sugestoes = []
    for item in historicos:
        item = {**item, "origem": "historico"}
        vistos.add(item["candidato_id"])
        sugestoes.append(item)
    for item in _candidatos_aderentes_vaga(db, vaga):
        if item["candidato_id"] not in vistos:
            sugestoes.append(item)
    return sugestoes


def _pode_ver_todas_vagas(db: Session, recrutador: Optional[Recrutador]) -> bool:
    if recrutador is None:
        return False
    return permissoes_recrutador(db, recrutador).get("vagas") in {"visualizar", "editar"}


@router.get("/vagas", response_model=list[VagaOut])
def listar_vagas(
    area: Optional[str] = None,
    status: Optional[str] = STATUS_PUBLICO_PADRAO,
    db: Session = Depends(get_db),
    recrutador: Optional[Recrutador] = Depends(get_recrutador_opcional),
):
    """Sem um recrutador autenticado com permissão de Vagas, a listagem só
    pode enxergar vagas com status "publicada" — qualquer outro valor de
    `status` (incluindo "all") é ignorado nesse caso."""
    if status != STATUS_PUBLICO_PADRAO and not _pode_ver_todas_vagas(db, recrutador):
        status = STATUS_PUBLICO_PADRAO

    query = db.query(Vaga)
    if status and status != "all":
        query = query.filter(Vaga.status == status)
    if area:
        query = query.filter(Vaga.area == area)
    vagas = query.order_by(Vaga.id).all()
    contagens = _contagem_candidatos_por_vaga(db, [v.id for v in vagas])
    for vaga in vagas:
        vaga.total_candidatos = contagens.get(vaga.id, 0)
    return vagas


@router.get("/vagas/{vaga_id}", response_model=VagaOut)
def obter_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    recrutador: Optional[Recrutador] = Depends(get_recrutador_opcional),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    if vaga.status != STATUS_PUBLICO_PADRAO and not _pode_ver_todas_vagas(db, recrutador):
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    vaga.total_candidatos = _contagem_candidatos_por_vaga(db, [vaga_id]).get(vaga_id, 0)
    return vaga


@router.post("/vagas/{vaga_id}/visualizar", status_code=204)
def registrar_visualizacao(vaga_id: int, db: Session = Depends(get_db)):
    """Chamado pelo site público a cada clique em 'Candidatar-se' — contador
    simples de visualizações, sem autenticação (ação do candidato anônimo)."""
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    vaga.visualizacoes = (vaga.visualizacoes or 0) + 1
    db.commit()


@router.post("/vagas", response_model=VagaOut, status_code=201)
def criar_vaga(
    payload: VagaCreate,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    dados = payload.dict()
    vaga_clonada_de_id = dados.pop("vaga_clonada_de_id", None)
    vaga_origem = db.get(Vaga, vaga_clonada_de_id) if vaga_clonada_de_id else None
    if vaga_clonada_de_id and not vaga_origem:
        raise HTTPException(status_code=400, detail="Vaga de origem não encontrada")
    perfil = db.get(PerfilVaga, dados["perfil_vaga_id"]) if dados.get("perfil_vaga_id") else None
    if dados.get("perfil_vaga_id") and not perfil:
        raise HTTPException(status_code=400, detail="Perfil de vaga não encontrado")
    # Uma clonagem deve manter o retrato dos critérios da vaga original. Uma
    # vaga criada do zero continua herdando a configuração atual do perfil.
    if vaga_origem is None:
        _herdar_avaliacao_do_perfil(dados, perfil)
    # Candidatos são vinculados diretamente à origem apenas quando ela está
    # encerrada. Nos demais casos, o reaproveitamento continua procurando
    # vagas encerradas do mesmo perfil, como no fluxo anterior à alteração.
    if vaga_origem and vaga_origem.status == "encerrada":
        dados["vaga_origem_id"] = vaga_origem.id
    _validar_vaga(dados)
    vaga = Vaga(**dados)
    if vaga.status == STATUS_PUBLICO_PADRAO:
        vaga.publicado_em = datetime.utcnow()
    db.add(vaga)
    db.flush()
    vaga.codigo = gerar_codigo_vaga(vaga)
    if vaga_origem:
        registrar_auditoria(
            db,
            "clonou",
            "vaga",
            vaga.id,
            f'Clonou a vaga "{vaga_origem.titulo}" para "{vaga.titulo}" ({vaga.codigo}).',
            recrutador.nome,
        )
    else:
        registrar_auditoria(db, "criou", "vaga", vaga.id, f'Criou a vaga "{vaga.titulo}" ({vaga.codigo}).', recrutador.nome)
    db.commit()
    db.refresh(vaga)
    vaga.candidatos_reaproveitados = 0
    vaga.candidatos_reaproveitaveis = _serializar_reaproveitaveis(db, vaga)
    vaga.candidatos_sugeridos = (
        _serializar_sugestoes_publicacao(db, vaga)
        if vaga.status == STATUS_PUBLICO_PADRAO else []
    )
    vaga.total_candidatos = 0
    return vaga


@router.post("/vagas/{vaga_id}/clonar", response_model=VagaCloneOut)
def clonar_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    """Monta os dados da cópia sem criar nenhum registro no banco.

    A vaga só passa a existir quando o formulário é salvo em POST /vagas.
    """
    original = db.get(Vaga, vaga_id)
    if not original:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")

    campos = list(VagaBase.model_fields.keys())
    dados = {campo: getattr(original, campo) for campo in campos}
    # O título do clone identifica objetivamente a vaga de origem, sem o
    # sufixo genérico "(cópia)".
    dados["titulo"] = dados["titulo"] + " (" + (original.codigo or ("#" + str(original.id))) + ")"
    dados["status"] = "rascunho"

    dados["vaga_clonada_de_id"] = original.id
    return dados


@router.post("/vagas/{vaga_id}/reaproveitar-candidatos", response_model=ReaproveitamentoResultadoOut)
def reaproveitar_candidatos(
    vaga_id: int,
    payload: ReaproveitarCandidaturasInput,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    """Confirma explicitamente as candidaturas escolhidas no modal.

    A elegibilidade é recalculada no servidor no momento da confirmação; IDs
    enviados pelo navegador nunca bastam para burlar status, perfil ou origem.
    """
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    if vaga.status == "encerrada":
        raise HTTPException(status_code=400, detail="Não é possível incluir candidatos em vaga encerrada")

    permitidas = {candidatura.id: (candidatura, origem) for candidatura, origem, _ in _candidaturas_reaproveitaveis(db, vaga)}
    ids = list(dict.fromkeys(payload.candidaturas_origem_ids))
    invalidas = [origem_id for origem_id in ids if origem_id not in permitidas]
    if invalidas:
        raise HTTPException(status_code=400, detail="Há candidatos que não estão mais elegíveis para reaproveitamento.")

    reaproveitados = 0
    candidatos_incluidos = set()
    for origem_id in ids:
        candidatura_origem, vaga_origem = permitidas[origem_id]
        existe = db.query(Candidatura.id).filter_by(vaga_id=vaga.id, candidato_id=candidatura_origem.candidato_id).first()
        if existe:
            continue
        nova_candidatura = Candidatura(candidato_id=candidatura_origem.candidato_id, vaga_id=vaga.id, status="inscritos")
        db.add(nova_candidatura)
        db.flush()
        identificacao_origem = vaga_origem.codigo or ("#" + str(vaga_origem.id))
        db.add(CandidaturaHistorico(
            candidatura_id=nova_candidatura.id,
            status="inscritos",
            alterado_por=recrutador.nome,
            observacao='Reaproveitado da vaga encerrada "{}" ({}); histórico anterior preservado.'.format(vaga_origem.titulo, identificacao_origem),
        ))
        candidatos_incluidos.add(candidatura_origem.candidato_id)
        reaproveitados += 1

    ids_candidatos = list(dict.fromkeys(payload.candidato_ids))
    sugestoes_cargo = {
        item["candidato_id"]: item
        for item in (_candidatos_aderentes_vaga(db, vaga) if vaga.status == STATUS_PUBLICO_PADRAO else [])
    }
    invalidos = [candidato_id for candidato_id in ids_candidatos if candidato_id not in sugestoes_cargo]
    if invalidos:
        raise HTTPException(status_code=400, detail="Há candidatos que não estão mais aderentes ou disponíveis para esta vaga.")
    for candidato_id in ids_candidatos:
        if candidato_id in candidatos_incluidos:
            continue
        existe = db.query(Candidatura.id).filter_by(vaga_id=vaga.id, candidato_id=candidato_id).first()
        if existe:
            continue
        sugestao = sugestoes_cargo[candidato_id]
        nova_candidatura = Candidatura(candidato_id=candidato_id, vaga_id=vaga.id, status="inscritos")
        db.add(nova_candidatura)
        db.flush()
        db.add(CandidaturaHistorico(
            candidatura_id=nova_candidatura.id,
            status="inscritos",
            alterado_por=recrutador.nome,
            observacao=(
                'Selecionado no Banco de Talentos pela aderência ao cargo "{}" ({}% de correspondência com o título da vaga).'
                .format(sugestao["cargo_aderente"], sugestao["pontuacao_titulo"])
            ),
        ))
        candidatos_incluidos.add(candidato_id)
        reaproveitados += 1
    if reaproveitados:
        registrar_auditoria(db, "reaproveitou candidatos", "vaga", vaga.id, f"Incluiu {reaproveitados} candidato(s) reaproveitado(s) na vaga.", recrutador.nome)
    db.commit()
    return {"candidatos_reaproveitados": reaproveitados}


@router.put("/vagas/{vaga_id}", response_model=VagaOut)
def atualizar_vaga(
    vaga_id: int,
    payload: VagaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    # Encerramento é o registro final do processo. Não é permitido reabrir
    # nem alterar seus dados pelo cadastro de vagas; mudanças automáticas de
    # ocupação seguem o fluxo próprio das candidaturas, não este endpoint.
    if vaga.status == "encerrada":
        raise HTTPException(status_code=400, detail="Vagas encerradas não podem ser alteradas.")

    dados = payload.dict(exclude_unset=True)
    status_anterior = vaga.status
    perfil_id = dados.get("perfil_vaga_id", vaga.perfil_vaga_id)
    perfil = db.get(PerfilVaga, perfil_id) if perfil_id else None
    if perfil_id and not perfil:
        raise HTTPException(status_code=400, detail="Perfil de vaga não encontrado")
    deve_herdar = not dados.get("pesos_iaap_personalizados", vaga.pesos_iaap_personalizados)
    if deve_herdar and ("perfil_vaga_id" in dados or "pesos_iaap_personalizados" in dados):
        _herdar_avaliacao_do_perfil(dados, perfil)
    smin = dados.get("salario_minimo", vaga.salario_minimo)
    smax = dados.get("salario_maximo", vaga.salario_maximo)
    _validar_vaga({**dados, "salario_minimo": smin, "salario_maximo": smax}, vaga_atual=vaga)

    quantidade_final = dados.get("quantidade", vaga.quantidade)
    if dados.get("status", vaga.status) == STATUS_PUBLICO_PADRAO and quantidade_final <= vaga.quantidade_preenchida:
        # Publicada sem posição livre aparecia no site, mas ninguém mais
        # conseguia ser aprovado.
        raise HTTPException(
            status_code=400,
            detail=(
                f"Todas as {vaga.quantidade_preenchida} posição(ões) desta vaga já estão preenchidas. Para mantê-la "
                "publicada, aumente a quantidade; para finalizar, altere o status para Encerrada."
            ),
        )

    configuracao_mudou = any(
        campo in dados and dados[campo] != getattr(vaga, campo)
        for campo in _CAMPOS_AVALIACAO_IAAP
    )
    for field, value in dados.items():
        setattr(vaga, field, value)
    if configuracao_mudou:
        vaga.avaliacao_iaap_versao = (vaga.avaliacao_iaap_versao or 1) + 1
    if vaga.status == STATUS_PUBLICO_PADRAO and vaga.publicado_em is None:
        vaga.publicado_em = datetime.utcnow()
    vaga.atualizado_em = datetime.utcnow()
    registrar_auditoria(db, "atualizou", "vaga", vaga.id, f'Atualizou a vaga "{vaga.titulo}".', _recrutador.nome)
    db.commit()
    db.refresh(vaga)
    vaga.candidatos_sugeridos = (
        _serializar_sugestoes_publicacao(db, vaga)
        if status_anterior != STATUS_PUBLICO_PADRAO and vaga.status == STATUS_PUBLICO_PADRAO else []
    )
    return vaga


@router.delete("/vagas/{vaga_id}", status_code=204)
def remover_vaga(
    vaga_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("vagas", editar=True)),
):
    vaga = db.get(Vaga, vaga_id)
    if not vaga:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    # Candidaturas guardam o histórico do processo seletivo de cada candidato;
    # o banco recusaria a exclusão (antes virava erro 500).
    candidaturas = db.query(Candidatura).filter(Candidatura.vaga_id == vaga.id).count()
    if candidaturas:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Esta vaga tem {candidaturas} candidatura(s) e não pode ser excluída, para não perder o "
                "histórico dos candidatos. Altere o status para Cancelada ou Encerrada."
            ),
        )
    # Sem candidaturas, o que ainda aponta para a vaga é descartável: sugestões
    # da IAAP e análises de triagem saem junto; cópias (clonagem) ficam.
    db.query(SugestaoVagaIAAP).filter(SugestaoVagaIAAP.vaga_id == vaga.id).delete(synchronize_session=False)
    db.query(AnaliseCompatibilidadeHistorico).filter(
        AnaliseCompatibilidadeHistorico.vaga_id == vaga.id
    ).delete(synchronize_session=False)
    db.query(Vaga).filter(Vaga.vaga_origem_id == vaga.id).update({Vaga.vaga_origem_id: None}, synchronize_session=False)
    registrar_auditoria(db, "excluiu", "vaga", vaga.id, f'Excluiu a vaga "{vaga.titulo}".', _recrutador.nome)
    db.delete(vaga)
    db.commit()


@router.get("/areas")
def listar_areas(db: Session = Depends(get_db)):
    rows = db.query(Vaga.area).filter(Vaga.status == STATUS_PUBLICO_PADRAO).all()
    counts: dict[str, int] = {}
    for (area,) in rows:
        counts[area] = counts.get(area, 0) + 1
    return [{"area": area, "total": total} for area, total in counts.items()]


@router.get("/stats")
def stats(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("dashboard")),
):
    publicadas = db.query(Vaga).filter(Vaga.status == STATUS_PUBLICO_PADRAO).all()
    localizacoes = {v.localizacao for v in publicadas}
    return {
        "total_abertas": len(publicadas),
        "total_unidades": len(localizacoes) or 1,
    }
