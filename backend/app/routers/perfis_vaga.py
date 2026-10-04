from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..avaliacao_iaap import validar_configuracao_avaliacao
from ..llm_gateway import gerar_stream_llm, modo_da_tarefa, tarefa_versionada
from ..models import PerfilVaga, Recrutador, Vaga
from ..schemas import PerfilVagaCreate, PerfilVagaOut, PerfilVagaUpdate
from ..security import exigir_permissao

router = APIRouter(prefix="/api/perfis-vaga", tags=["perfis-vaga"])


class GerarDescricaoRequest(BaseModel):
    titulo: str


def _montar_prompt_descricao(titulo: str) -> str:
    """Template estruturado (3 seções) fornecido pelo usuário — substituiu a
    versão anterior (descrição curta de 2-3 frases + exemplos few-shot dos
    perfis já cadastrados). Essa nova versão é deliberadamente genérica/de
    mercado ("não invente informações específicas de uma empresa"), então os
    exemplos few-shot da Arqplast foram removidos — eram um recurso da
    abordagem antiga, incompatível com o objetivo aqui de descrever o cargo
    como ele é entendido no mercado em geral, não só nesta empresa.
    Originalmente tinha uma 5ª seção ("Resumo do perfil ideal"), removida a
    pedido do usuário por ser redundante com "Perfil da vaga". Depois a
    seção "Conhecimentos desejáveis" também foi removida — o formulário de
    Perfil de Vaga já tem campos próprios para isso ("Requisitos
    indispensáveis"/"Requisitos desejáveis"), então esse conteúdo não deve
    ser gerado dentro do campo Descrição, para não duplicar."""
    return (
        "Você é um especialista em Recursos Humanos e descrição de cargos. "
        f"Analise o cargo de {titulo} e crie uma descrição simples, objetiva "
        "e profissional, organizada exatamente nestas seções:\n\n"
        "O que é a vaga: explique de forma clara qual é a função desse "
        "profissional dentro de uma empresa, qual é o principal objetivo do "
        "cargo e em que tipo de atividade ele normalmente atua.\n"
        "Principais atividades: liste de 5 a 8 atividades comuns e "
        "relevantes desse cargo.\n"
        "Perfil da vaga: descreva qual tipo de profissional costuma se "
        "encaixar melhor nessa função, considerando nível de experiência, "
        "conhecimentos técnicos, características comportamentais, "
        "capacidade de organização, comunicação, autonomia e relacionamento "
        "com equipe, clientes ou outras áreas.\n\n"
        "Regras: use linguagem simples e profissional; seja direto e "
        "objetivo; não crie uma descrição excessivamente longa; não invente "
        "informações específicas de uma empresa; adapte o conteúdo ao nível "
        "e à natureza do cargo; evite requisitos exagerados ou "
        "incompatíveis com a função; caso o cargo tenha diferentes "
        "interpretações no mercado, utilize a versão mais comum e sinalize "
        "isso brevemente.\n\n"
        "Entregue a resposta de forma clara, organizada e fácil de "
        "entender. Comece direto pela seção 'O que é a vaga' — não repita "
        "o nome do cargo como título antes disso. Não use formatação "
        "markdown (sem **negrito**, sem #, sem asteriscos) — escreva em "
        "texto simples, com o nome de cada seção seguido de dois-pontos, e "
        "use um travessão (-) por item nas listas."
    )


def _validar_descricao_gerada(texto: str) -> None:
    normalizado = texto.lower()
    secoes = ["o que é a vaga", "principais atividades", "perfil da vaga"]
    if not all(secao in normalizado for secao in secoes):
        raise ValueError("A resposta não respeitou as seções obrigatórias do perfil de vaga.")


@router.post("/gerar-descricao")
def gerar_descricao_com_ia(
    payload: GerarDescricaoRequest,
    modo_llm: str = Depends(modo_da_tarefa("perfis_vaga.gerar-descricao")),
    _recrutador: Recrutador = Depends(exigir_permissao("perfis_vaga", editar=True)),
):
    titulo = payload.titulo.strip()
    if not titulo:
        raise HTTPException(status_code=400, detail="Informe o título do cargo antes de gerar a descrição.")

    prompt = _montar_prompt_descricao(titulo)
    # num_predict maior que o padrão — o template (3 seções: o que é a vaga,
    # atividades, perfil) gera uma resposta mais longa que uma descrição curta.
    return gerar_stream_llm(
        prompt,
        modo=modo_llm,
        num_ctx=2048,
        num_predict=900,
        tarefa=tarefa_versionada("perfis_vaga.gerar-descricao"),
        validar=_validar_descricao_gerada,
    )


@router.get("", response_model=list[PerfilVagaOut])
def listar_perfis_vaga(
    db: Session = Depends(get_db),
    # O cadastro de vagas usa a lista para "Preencher a partir de um perfil".
    _recrutador: Recrutador = Depends(exigir_permissao("perfis_vaga", ou=("vagas",))),
):
    return db.query(PerfilVaga).order_by(PerfilVaga.titulo).all()


@router.post("", response_model=PerfilVagaOut, status_code=201)
def criar_perfil_vaga(
    payload: PerfilVagaCreate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("perfis_vaga", editar=True)),
):
    if db.query(PerfilVaga).filter(PerfilVaga.titulo == payload.titulo).first():
        raise HTTPException(status_code=409, detail="Já existe um perfil de vaga com esse título")
    dados = payload.dict()
    validar_configuracao_avaliacao(dados)
    perfil = PerfilVaga(**dados)
    db.add(perfil)
    db.commit()
    db.refresh(perfil)
    return perfil


@router.put("/{perfil_id}", response_model=PerfilVagaOut)
def atualizar_perfil_vaga(
    perfil_id: int,
    payload: PerfilVagaUpdate,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("perfis_vaga", editar=True)),
):
    perfil = db.get(PerfilVaga, perfil_id)
    if not perfil:
        raise HTTPException(status_code=404, detail="Perfil de vaga não encontrado")

    dados = payload.dict(exclude_unset=True)
    validar_configuracao_avaliacao(dados, perfil)
    novo_titulo = dados.get("titulo")
    if novo_titulo and novo_titulo != perfil.titulo:
        if db.query(PerfilVaga).filter(PerfilVaga.titulo == novo_titulo).first():
            raise HTTPException(status_code=409, detail="Já existe um perfil de vaga com esse título")

    for field, value in dados.items():
        setattr(perfil, field, value)
    db.commit()
    db.refresh(perfil)
    return perfil


@router.delete("/{perfil_id}", status_code=204)
def remover_perfil_vaga(
    perfil_id: int,
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(exigir_permissao("perfis_vaga", editar=True)),
):
    perfil = db.get(PerfilVaga, perfil_id)
    if not perfil:
        raise HTTPException(status_code=404, detail="Perfil de vaga não encontrado")
    # As vagas guardam a própria cópia dos dados; o vínculo com o perfil
    # alimenta o filtro por perfil dos indicadores. Antes virava erro 500.
    vagas = db.query(Vaga).filter(Vaga.perfil_vaga_id == perfil.id).order_by(Vaga.id).all()
    if vagas:
        exemplos = ", ".join(v.codigo or v.titulo for v in vagas[:5]) + (" …" if len(vagas) > 5 else "")
        raise HTTPException(
            status_code=409,
            detail=f"Este perfil é usado por {len(vagas)} vaga(s) ({exemplos}) e não pode ser excluído.",
        )
    db.delete(perfil)
    db.commit()
