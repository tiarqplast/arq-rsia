"""Talent IAAP: busca de profissionais em bases externas (via treg.to).

Cada busca gasta saldo da conta treg (centavos de dólar), por isso:
- sem `filtros`, a IAAP interpreta a `consulta` e a busca roda em seguida;
  com `filtros` (chips revisados no painel), a IA não é chamada;
- a Icypeas só entra quando o painel pede (`fontes`), no "buscar mais";
- toda busca fica no histórico (talent_buscas) e pode ser reaberta sem
  novo custo; os perfis externos são apagados após TALENT_RETENCAO_DIAS;
- toda chamada paga vai para a auditoria com o custo cobrado.

Permissão `talent_iaap`: "visualizar" abre a tela e o histórico (sem
custo); "editar" faz buscas pagas. Importar exige também editar o Banco de
Talentos.
"""
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config, talent_fontes, talent_iaap, treg_client
from ..auditoria import registrar_auditoria
from ..database import get_db
from ..llm_gateway import modo_da_tarefa
from ..models import Candidato, Recrutador, TalentBusca
from ..schemas import (
    BuscaTalentIAAPInput,
    ContatoPerfilTalentInput,
    ContatoPerfilTalentOut,
    BuscaTalentIAAPOut,
    ImportarPerfilTalentInput,
    PerfilImportadoOut,
    StatusTalentIAAPOut,
    TalentBuscaResumoOut,
)
from ..security import exigir_permissao

router = APIRouter(prefix="/api/talent-iaap", tags=["talent-iaap"])

FONTES = ("exa", "icypeas")


def _http_do_treg(erro: treg_client.TregError) -> HTTPException:
    if erro.status == 402:
        return HTTPException(status_code=402, detail=str(erro))
    if erro.status in (429, 503):
        return HTTPException(status_code=503, detail=str(erro))
    return HTTPException(status_code=502, detail=str(erro))


def _fontes(busca: TalentBusca) -> list[str]:
    return [f for f in (busca.fontes or "").split(",") if f]


def _montar_resposta(db: Session, busca: TalentBusca, custo_micro: int = 0, avisos: list[str] | None = None,
                     fontes_usadas: list[str] | None = None) -> BuscaTalentIAAPOut:
    """Nota e `no_banco` são recalculados a cada resposta (sem custo): ao
    reabrir o histórico, valem as regras de pontuação atuais e quem foi
    importado depois da busca já aparece como "confirmado"."""
    filtros = json.loads(busca.filtros)
    perfis = [r["perfil"] for r in json.loads(busca.resultados)] if busca.resultados else []
    salvos = talent_iaap.ordenar([{"perfil": p, **talent_iaap.avaliar_perfil(p, filtros)} for p in perfis])
    no_banco = talent_iaap.localizar_no_banco(db, [r["perfil"] for r in salvos])
    return BuscaTalentIAAPOut(
        busca_id=busca.id,
        filtros=filtros,
        descricao_usada=busca.descricao_usada,
        fontes_usadas=fontes_usadas if fontes_usadas is not None else _fontes(busca),
        resultados=[{**r, "no_banco": banco} for r, banco in zip(salvos, no_banco)],
        custo_usd=custo_micro / 1_000_000,
        custo_total_usd=busca.custo_micro / 1_000_000,
        avisos=avisos or [],
        total_estimado_icypeas=busca.total_estimado_icypeas,
        mais_icypeas=bool(busca.pagina_icypeas),
        expurgada=busca.resultados_expurgados_em is not None,
    )


@router.get("/status", response_model=StatusTalentIAAPOut)
def status_talent_iaap(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("talent_iaap")),
):
    custo_micro, buscas = talent_iaap.gasto_do_mes(db)
    return StatusTalentIAAPOut(
        configurado=treg_client.credenciais_configuradas(),
        custo_maximo_usd=config.TREG_CUSTO_MAXIMO_USD,
        gasto_mes_usd=custo_micro / 1_000_000,
        buscas_mes=buscas,
        retencao_dias=config.TALENT_RETENCAO_DIAS,
    )


@router.get("/buscas", response_model=list[TalentBuscaResumoOut])
def listar_buscas(
    limite: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("talent_iaap")),
):
    if talent_iaap.expurgar_resultados_antigos(db):
        db.commit()
    buscas = db.query(TalentBusca).order_by(TalentBusca.criado_em.desc(), TalentBusca.id.desc()).limit(limite).all()
    return [
        TalentBuscaResumoOut(
            id=b.id, consulta=b.consulta, descricao_usada=b.descricao_usada, fontes=_fontes(b),
            total_perfis=b.total_perfis, custo_usd=b.custo_micro / 1_000_000, recrutador_nome=b.recrutador_nome,
            criado_em=b.criado_em, expurgada=b.resultados_expurgados_em is not None,
        )
        for b in buscas
    ]


@router.get("/buscas/{busca_id}", response_model=BuscaTalentIAAPOut)
def abrir_busca(
    busca_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("talent_iaap")),
):
    if talent_iaap.expurgar_resultados_antigos(db):
        db.commit()
    busca = db.get(TalentBusca, busca_id)
    if not busca:
        raise HTTPException(status_code=404, detail="Busca não encontrada.")
    return _montar_resposta(db, busca)


@router.post("/buscar", response_model=BuscaTalentIAAPOut)
def buscar_talentos_externos(
    payload: BuscaTalentIAAPInput,
    db: Session = Depends(get_db),
    modo_llm: str = Depends(modo_da_tarefa("talent.busca.interpretar")),
    recrutador: Recrutador = Depends(exigir_permissao("talent_iaap", editar=True)),
):
    if not treg_client.credenciais_configuradas():
        raise HTTPException(status_code=503, detail="Talent IAAP desligada: configure TREG_TOKEN no backend/.env.")
    fontes = [f for f in FONTES if f in set(payload.fontes)]
    if not fontes:
        raise HTTPException(status_code=422, detail="Escolha ao menos uma fonte de busca (exa ou icypeas).")

    talent_iaap.expurgar_resultados_antigos(db)
    anterior = None
    if payload.busca_id is not None:
        anterior = db.get(TalentBusca, payload.busca_id)
        if not anterior:
            raise HTTPException(status_code=404, detail="Busca não encontrada.")
        if anterior.resultados_expurgados_em is not None:
            raise HTTPException(status_code=409, detail="Os perfis desta busca já foram apagados pelo prazo de retenção. Faça uma nova busca.")

    if payload.filtros is not None:
        filtros = talent_iaap.normalizar_filtros(payload.filtros.model_dump())
    elif (payload.consulta or "").strip():
        try:
            filtros = talent_iaap.interpretar_consulta(payload.consulta.strip(), modo=modo_llm)
        except ValueError:
            raise HTTPException(status_code=502, detail="A IAAP não devolveu critérios válidos. Tente reformular a busca.")
    else:
        raise HTTPException(status_code=422, detail="Descreva o profissional que você procura.")
    if talent_iaap.filtros_vazios(filtros):
        raise HTTPException(status_code=422, detail="Não identifiquei nenhum critério. Cite o cargo, a região ou o setor.")

    descricao = talent_iaap.descricao_para_busca(filtros)
    listas, avisos, erros, usadas = [], [], [], []
    custo_micro, chamadas = 0, 0
    total_icypeas = anterior.total_estimado_icypeas if anterior else None
    pagina_icypeas = anterior.pagina_icypeas if anterior else None
    for fonte in fontes:
        try:
            if fonte == "exa":
                resultado = talent_fontes.buscar_exa(descricao, payload.quantidade)
            else:
                if not filtros["cargos"]:
                    avisos.append("A busca ampliada (Icypeas) precisa de ao menos um cargo.")
                    continue
                # Mesmos cargos/cidades: segue da página guardada; critérios
                # mudados recomeçam da primeira página.
                mesma_consulta = anterior and json.loads(anterior.filtros).get("cargos") == filtros["cargos"] \
                    and json.loads(anterior.filtros).get("cidades") == filtros["cidades"]
                resultado = talent_fontes.buscar_icypeas(
                    filtros["cargos"], filtros["cidades"], payload.quantidade,
                    anterior.pagina_icypeas if mesma_consulta else None,
                )
                total_icypeas, pagina_icypeas = resultado.total_estimado, resultado.proxima_pagina
        except treg_client.TregError as erro:
            erros.append(erro)
            avisos.append(f"{fonte}: {erro}")
            continue
        custo_micro += resultado.custo_micro
        chamadas += 1
        listas.append(resultado.perfis)
        usadas.append(fonte)
    if not usadas:
        if erros:
            raise _http_do_treg(erros[0])
        raise HTTPException(status_code=422, detail=avisos[0] if avisos else "Nenhuma fonte disponível.")

    # No "buscar mais", os perfis já exibidos vêm primeiro e todos são
    # reavaliados com os critérios atuais (o recrutador pode tê-los ajustado).
    ja_exibidos = [r["perfil"] for r in json.loads(anterior.resultados or "[]")] if anterior else []
    perfis = talent_fontes.mesclar_perfis(ja_exibidos, *listas)
    resultados = talent_iaap.ordenar([{"perfil": p, **talent_iaap.avaliar_perfil(p, filtros)} for p in perfis])

    busca = anterior or TalentBusca(recrutador_id=recrutador.id, recrutador_nome=recrutador.nome,
                                    consulta=(payload.consulta or "").strip() or None,
                                    custo_micro=0, chamadas=0, fontes="")
    busca.filtros = json.dumps(filtros, ensure_ascii=False)
    busca.descricao_usada = descricao
    busca.fontes = ",".join(f for f in FONTES if f in set(_fontes(busca)) | set(usadas))
    busca.resultados = json.dumps(resultados, ensure_ascii=False)
    busca.total_perfis = len(resultados)
    busca.custo_micro += custo_micro
    busca.chamadas += chamadas
    busca.total_estimado_icypeas, busca.pagina_icypeas = total_icypeas, pagina_icypeas
    busca.atualizado_em = datetime.utcnow()
    if anterior is None:
        db.add(busca)
    db.flush()

    custo_usd = custo_micro / 1_000_000
    origem = f'"{payload.consulta.strip()[:200]}"' if payload.filtros is None else "critérios revisados"
    acao = f"Continuou a busca externa #{busca.id}" if anterior else f"Busca externa #{busca.id}"
    registrar_auditoria(
        db, "buscou talentos externos", "talent_iaap", busca.id,
        f'{acao} ({", ".join(usadas)}) por {origem} — descrição "{descricao[:200]}": '
        f"{len(resultados)} perfil(is), custo US$ {custo_usd:.4f}.",
        recrutador.nome,
    )
    db.commit()
    db.refresh(busca)
    return _montar_resposta(db, busca, custo_micro, avisos, usadas)


@router.post("/buscas/{busca_id}/importar", response_model=PerfilImportadoOut, status_code=201)
def importar_perfil(
    busca_id: int,
    payload: ImportarPerfilTalentInput,
    db: Session = Depends(get_db),
    _talent: Recrutador = Depends(exigir_permissao("talent_iaap", editar=True)),
    recrutador: Recrutador = Depends(exigir_permissao("banco_talentos", editar=True)),
):
    """Cria no Banco de Talentos o candidato de um perfil externo da busca.
    Sem e-mail é permitido (o perfil público não traz contato); o cadastro
    fica com origem "talent_iaap" e marcado como prospectado até a pessoa
    se cadastrar pelo site com o consentimento LGPD."""
    if not payload.confirmacao_lgpd:
        raise HTTPException(status_code=400, detail="Confirme o uso dos dados para oportunidade profissional e a informação da origem no primeiro contato.")
    busca = db.get(TalentBusca, busca_id)
    if not busca:
        raise HTTPException(status_code=404, detail="Busca não encontrada.")
    perfis = [r["perfil"] for r in json.loads(busca.resultados)] if busca.resultados else []
    perfil = next((p for p in perfis if p["fonte"] == payload.fonte and p.get("id_externo") == payload.id_externo), None)
    if not perfil:
        detalhe = ("Os perfis desta busca já foram apagados pelo prazo de retenção." if busca.resultados_expurgados_em
                   else "Perfil não encontrado nesta busca.")
        raise HTTPException(status_code=404, detail=detalhe)

    email = (payload.email or "").strip().lower() or None
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=422, detail="E-mail inválido.")
    if email:
        existente = db.query(Candidato).filter(func.lower(Candidato.email) == email).first()
        if existente:
            raise HTTPException(status_code=409, detail=f"Este e-mail já pertence a {existente.nome} (ID {existente.id}).")
    [no_banco] = talent_iaap.localizar_no_banco(db, [perfil])
    if no_banco and no_banco["confianca"] == "confirmado":
        raise HTTPException(status_code=409, detail=f'{no_banco["nome"]} já está no Banco de Talentos (ID {no_banco["candidato_id"]}).')
    if no_banco and not payload.confirmar_homonimo:
        raise HTTPException(status_code=409, detail=f'Já existe "{no_banco["nome"]}" no Banco de Talentos (ID {no_banco["candidato_id"]}). Confira se é outra pessoa antes de importar.')

    candidato = talent_iaap.criar_candidato_de_perfil(db, perfil, email)
    # Telefone buscado antes na Talent IAAP já entra no cadastro.
    telefone = (perfil.get("contato") or {}).get("telefone")
    if telefone and not candidato.telefone:
        candidato.telefone = telefone
    registrar_auditoria(
        db, "importou perfil externo", "candidato", candidato.id,
        f'Importou "{candidato.nome}" da Talent IAAP (busca #{busca.id}, fonte {perfil["fonte"]}, '
        f'{perfil.get("linkedin_url") or "sem LinkedIn"}) para o Banco de Talentos, '
        f'{"com e-mail informado" if email else "sem e-mail"}. Base legal: legítimo interesse — o recrutador confirmou '
        "o uso para oportunidade profissional e que informará a origem dos dados no primeiro contato.",
        recrutador.nome,
    )
    try:
        db.commit()
    except IntegrityError:  # mesmo e-mail gravado em paralelo
        db.rollback()
        raise HTTPException(status_code=409, detail="Este e-mail já está associado a outro cadastro.")
    return PerfilImportadoOut(candidato_id=candidato.id, nome=candidato.nome)


def _perfil_da_busca(busca: TalentBusca, fonte: str, id_externo: str) -> tuple[list[dict], dict]:
    resultados = json.loads(busca.resultados) if busca.resultados else []
    for r in resultados:
        if r["perfil"]["fonte"] == fonte and r["perfil"].get("id_externo") == id_externo:
            return resultados, r["perfil"]
    detalhe = ("Os perfis desta busca já foram apagados pelo prazo de retenção." if busca.resultados_expurgados_em
               else "Perfil não encontrado nesta busca.")
    raise HTTPException(status_code=404, detail=detalhe)


@router.post("/buscas/{busca_id}/contato", response_model=ContatoPerfilTalentOut)
def buscar_contato_perfil(
    busca_id: int,
    payload: ContatoPerfilTalentInput,
    db: Session = Depends(get_db),
    recrutador: Recrutador = Depends(exigir_permissao("talent_iaap", editar=True)),
):
    """E-mail (com verificação de entrega) ou telefone de um perfil da busca,
    sob demanda — cada um é cobrado. O resultado, inclusive "não encontrado",
    fica no perfil guardado: pedir de novo não cobra."""
    busca = db.get(TalentBusca, busca_id)
    if not busca:
        raise HTTPException(status_code=404, detail="Busca não encontrada.")
    resultados, perfil = _perfil_da_busca(busca, payload.fonte, payload.id_externo)
    contato = perfil.setdefault("contato", {})
    if contato.get(f"{payload.tipo}_buscado_em"):
        return ContatoPerfilTalentOut(contato=contato, custo_usd=0, custo_total_usd=busca.custo_micro / 1_000_000)
    if not treg_client.credenciais_configuradas():
        raise HTTPException(status_code=503, detail="Talent IAAP desligada: configure TREG_TOKEN no backend/.env.")

    try:
        if payload.tipo == "email":
            achado = talent_fontes.buscar_email(perfil)
            contato.update(email=achado.valor, email_status=achado.status, email_status_bruto=achado.status_bruto)
        else:
            achado = talent_fontes.buscar_telefone(perfil, contato.get("email") if contato.get("email_status") != "invalido" else None)
            contato.update(telefone=achado.valor, telefone_tipo=achado.tipo_linha, telefone_status=achado.status)
    except ValueError as erro:
        raise HTTPException(status_code=422, detail=str(erro))
    except treg_client.TregError as erro:
        raise _http_do_treg(erro)
    agora = datetime.utcnow()
    contato[f"{payload.tipo}_buscado_em"] = agora.isoformat()
    busca.resultados = json.dumps(resultados, ensure_ascii=False)
    busca.custo_micro += achado.custo_micro
    busca.chamadas += len(achado.call_ids) or 1
    busca.atualizado_em = agora
    rotulo = "e-mail" if payload.tipo == "email" else "telefone"
    # Sem o dado em si na Auditoria: só o fato, o resultado e o custo.
    registrar_auditoria(
        db, "buscou contato de perfil externo", "talent_iaap", busca.id,
        f'Buscou o {rotulo} de "{perfil.get("nome")}" (busca #{busca.id}): '
        f'{"encontrado" if achado.valor else "não encontrado" + (" dentro do teto por chamada" if achado.status == "acima_do_teto" else "")}, '
        f'custo US$ {achado.custo_micro / 1_000_000:.4f}.',
        recrutador.nome,
    )
    db.commit()
    return ContatoPerfilTalentOut(contato=contato, custo_usd=achado.custo_micro / 1_000_000,
                                  custo_total_usd=busca.custo_micro / 1_000_000)
