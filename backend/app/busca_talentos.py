"""Busca inteligente do Banco de Talentos.

A IAAP só traduz a frase do recrutador ("quem passou pela Plasnew como
operador, região de Sorocaba") em filtros estruturados; a comparação com os
candidatos é determinística, para o resultado ser explicável e repetível.

Cada critério devolve evidência:
- "forte": dado estruturado — experiência extraída do currículo
  (app/perfil_profissional.py) ou campo do cadastro;
- "fraca": apenas uma menção no texto do currículo, para o recrutador conferir.

Critérios diferentes se somam (E); valores do mesmo critério são
alternativas (OU) — "Plasnew ou Jaguar", não "Plasnew e Jaguar".
"""
import json
import re
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy.orm import Session

from .cargos_aderentes import normalizar_cargos_aderentes
from .llm_gateway import gerar_texto_llm, tarefa_versionada
from .models import Candidato, CandidatoExperiencia
from .perfil_profissional import normalizar_busca

CRITERIOS = ("empresas", "cargos", "cidades", "estados", "formacao", "termos")
MAXIMO_POR_CRITERIO = 30
RAIO_TRECHO = 80

# Palavras que não identificam a empresa: "Jaguar Plásticos" deve casar com
# "Jaguar Ind. e Com. Ltda". Se só sobrarem siglas curtas ("Plásticos MB"),
# todas as palavras passam a ser exigidas.
_GENERICAS_EMPRESA = {
    "ltda", "sa", "s", "a", "me", "epp", "eireli", "cia", "grupo", "industria", "industrial",
    "ind", "comercio", "com", "de", "do", "da", "dos", "das", "e", "plasticos", "plastico",
    "plasticas", "embalagens", "brasil",
}
_LIGACOES = {"de", "do", "da", "dos", "das", "e", "em"}

_UFS = {
    "acre": "ac", "alagoas": "al", "amapa": "ap", "amazonas": "am", "bahia": "ba", "ceara": "ce",
    "distrito federal": "df", "espirito santo": "es", "goias": "go", "maranhao": "ma",
    "mato grosso": "mt", "mato grosso do sul": "ms", "minas gerais": "mg", "para": "pa",
    "paraiba": "pb", "parana": "pr", "pernambuco": "pe", "piaui": "pi", "rio de janeiro": "rj",
    "rio grande do norte": "rn", "rio grande do sul": "rs", "rondonia": "ro", "roraima": "rr",
    "santa catarina": "sc", "sao paulo": "sp", "sergipe": "se", "tocantins": "to",
}


def _uf(valor: Optional[str]) -> str:
    chave = normalizar_busca(valor)
    return _UFS.get(chave, chave)


def normalizar_filtros(dados) -> dict:
    """Garante o formato {criterio: [valores únicos]} venha da IA ou do painel."""
    if not isinstance(dados, dict):
        raise ValueError("Os filtros devem ser um objeto.")
    filtros = {}
    for criterio in CRITERIOS:
        valores = dados.get(criterio) or []
        if isinstance(valores, str):
            valores = [valores]
        if not isinstance(valores, list):
            raise ValueError(f"O critério {criterio} deve ser uma lista.")
        vistos, limpos = set(), []
        for valor in valores:
            texto = " ".join(str(valor or "").split())[:120]
            chave = normalizar_busca(texto)
            if chave and chave not in vistos:
                vistos.add(chave)
                limpos.append(texto)
        filtros[criterio] = limpos[:MAXIMO_POR_CRITERIO]
    return filtros


def filtros_vazios(filtros: dict) -> bool:
    return not any(filtros.get(criterio) for criterio in CRITERIOS)


def _montar_prompt(consulta: str) -> str:
    return (
        "Você ajuda uma recrutadora de uma indústria de plásticos a buscar "
        "candidatos no Banco de Talentos. Converta o pedido abaixo em filtros.\n"
        "- empresas: empresas onde o candidato trabalhou. Uma lista simples de "
        "nomes, um por linha, é uma lista de empresas. Copie cada nome como "
        "foi escrito, corrigindo apenas erros de digitação evidentes.\n"
        "- cargos: cargos/funções exercidos.\n"
        "- cidades e estados (sigla UF): onde o candidato mora ou trabalhou.\n"
        "- formacao: cursos ou formações.\n"
        "- termos: outras palavras-chave (máquinas, softwares, certificações).\n"
        "Deixe vazio o que o pedido não mencionar. Não invente filtros.\n\n"
        f"Pedido: \"\"\"\n{consulta[:3000]}\n\"\"\"\n\n"
        "Responda ESTRITAMENTE em JSON, sem texto fora dele: "
        '{"empresas": [], "cargos": [], "cidades": [], "estados": [], "formacao": [], "termos": []}'
    )


def _extrair_resposta(texto: str) -> dict:
    limpo = texto.strip().replace("```json", "").replace("```", "").strip()
    inicio, fim = limpo.find("{"), limpo.rfind("}")
    if inicio == -1 or fim <= inicio:
        raise ValueError("A resposta não contém um objeto JSON.")
    return normalizar_filtros(json.loads(limpo[inicio : fim + 1]))


def interpretar_consulta(consulta: str, modo: Optional[str] = None) -> dict:
    resultado = gerar_texto_llm(
        _montar_prompt(consulta),
        modo=modo,
        num_predict=800,
        temperature=0.0,
        tarefa=tarefa_versionada("banco.busca.interpretar"),
        validar=_extrair_resposta,
        json_estruturado=True,
    )
    return _extrair_resposta(resultado.texto)


# ---- Comparação ----

def _token_casa(token: str, alvo: list[str]) -> bool:
    if token in alvo:
        return True
    # Pequena diferença de grafia ("Rischioto" x "Rischiotto") só em palavras
    # longas, para "mb" não casar com "mg".
    return len(token) >= 5 and any(
        len(palavra) >= 4 and SequenceMatcher(None, token, palavra).ratio() >= 0.85 for palavra in alvo
    )


def empresa_casa(procurada: str, empresa: str) -> bool:
    """Compara nomes já normalizados (normalizar_busca)."""
    consulta, alvo = procurada.split(), empresa.split()
    if not consulta or not alvo:
        return False
    junto = "".join(consulta)
    if len(junto) >= 5 and junto in "".join(alvo):  # "Plas New" x "Plasnew Ltda"
        return True
    distintivas = [t for t in consulta if t not in _GENERICAS_EMPRESA] or consulta
    if all(len(t) <= 3 for t in distintivas):
        distintivas = consulta
    return all(_token_casa(t, alvo) for t in distintivas)


def expressao_casa(procurada: str, alvo: str) -> bool:
    """Cargo/formação: todas as palavras relevantes presentes ("operador
    injetora" casa com "Operador de Máquina Injetora")."""
    palavras = [t for t in procurada.split() if t not in _LIGACOES] or procurada.split()
    alvo_tokens = alvo.split()
    return bool(palavras and alvo_tokens) and all(_token_casa(t, alvo_tokens) for t in palavras)


def trecho_no_texto(procurada: str, texto: Optional[str]) -> Optional[str]:
    """Menção literal (palavras em sequência) no texto normalizado do currículo."""
    if not procurada or not texto:
        return None
    padrao = r"\b" + r"\s*".join(re.escape(t) for t in procurada.split()) + r"\b"
    mencao = re.search(padrao, texto)
    if not mencao:
        return None
    inicio, fim = max(0, mencao.start() - RAIO_TRECHO), mencao.end() + RAIO_TRECHO
    return ("…" if inicio else "") + texto[inicio:fim].strip() + ("…" if fim < len(texto) else "")


def _evidencia(criterio: str, valor: str, forca: str, trecho: str) -> dict:
    return {"criterio": criterio, "valor": valor, "forca": forca, "trecho": trecho}


def _descrever_experiencia(experiencia: CandidatoExperiencia) -> str:
    partes = [experiencia.empresa]
    if experiencia.cargo:
        partes.append(experiencia.cargo)
    periodo = " a ".join(p for p in (experiencia.inicio, experiencia.fim) if p)
    if periodo:
        partes.append(periodo)
    return " — ".join(partes)


def _avaliar_valor(criterio: str, valor: str, candidato: Candidato, experiencias: list) -> Optional[dict]:
    chave = normalizar_busca(valor)
    texto = candidato.curriculo_texto

    if criterio == "empresas":
        for experiencia in experiencias:
            if empresa_casa(chave, experiencia.empresa_normalizada):
                return _evidencia(criterio, valor, "forte", _descrever_experiencia(experiencia))
        if candidato.ultima_empresa and empresa_casa(chave, normalizar_busca(candidato.ultima_empresa)):
            return _evidencia(criterio, valor, "forte", f"Última empresa informada: {candidato.ultima_empresa}")
        # Se a IAAP já leu o currículo e não listou a empresa como emprego, a
        # menção é endereço/faculdade/etc. — não vale nem como evidência fraca.
        if candidato.perfil_indexado_em is None:
            trecho = trecho_no_texto(chave, texto)
            if trecho:
                return _evidencia(criterio, valor, "fraca", trecho)
        return None

    if criterio == "cargos":
        if candidato.ultimo_cargo and expressao_casa(chave, normalizar_busca(candidato.ultimo_cargo)):
            return _evidencia(criterio, valor, "forte", f"Último cargo: {candidato.ultimo_cargo}")
        for experiencia in experiencias:
            if experiencia.cargo and expressao_casa(chave, normalizar_busca(experiencia.cargo)):
                return _evidencia(criterio, valor, "forte", _descrever_experiencia(experiencia))
        for cargo in normalizar_cargos_aderentes(candidato.cargos_aderentes):
            if expressao_casa(chave, normalizar_busca(cargo)):
                return _evidencia(criterio, valor, "forte", f"Cargo aderente: {cargo}")

    elif criterio == "cidades":
        if candidato.cidade and normalizar_busca(candidato.cidade) == chave:
            return _evidencia(criterio, valor, "forte", f"Mora em {candidato.cidade}")
        for experiencia in experiencias:
            if experiencia.cidade and normalizar_busca(experiencia.cidade) == chave:
                return _evidencia(criterio, valor, "forte", _descrever_experiencia(experiencia) + f" ({experiencia.cidade})")

    elif criterio == "estados":
        if candidato.estado and _uf(candidato.estado) == _uf(valor):
            return _evidencia(criterio, valor, "forte", f"Estado: {candidato.estado}")
        return None  # sigla de duas letras no texto livre só geraria ruído

    elif criterio == "formacao":
        if candidato.formacao and expressao_casa(chave, normalizar_busca(candidato.formacao)):
            return _evidencia(criterio, valor, "forte", f"Formação: {candidato.formacao}")

    trecho = trecho_no_texto(chave, texto)
    return _evidencia(criterio, valor, "fraca", trecho) if trecho else None


def buscar(db: Session, filtros: dict) -> list[dict]:
    """Devolve [{candidato, pontuacao, evidencias}] dos candidatos que atendem
    a todos os critérios preenchidos, do mais aderente para o menos."""
    criterios = [c for c in CRITERIOS if filtros.get(c)]
    if not criterios:
        return []
    experiencias_por_candidato: dict = {}
    for experiencia in db.query(CandidatoExperiencia).order_by(CandidatoExperiencia.ordem).all():
        experiencias_por_candidato.setdefault(experiencia.candidato_id, []).append(experiencia)

    resultados = []
    for candidato in db.query(Candidato).all():
        experiencias = experiencias_por_candidato.get(candidato.id, [])
        evidencias, pontuacao = [], 0
        for criterio in criterios:
            achadas = [e for valor in filtros[criterio] if (e := _avaliar_valor(criterio, valor, candidato, experiencias))]
            if not achadas:
                break
            fortes = [e for e in achadas if e["forca"] == "forte"]
            evidencias.extend(fortes or achadas[:1])
            pontuacao += 2 if fortes else 1
        else:
            resultados.append({"candidato": candidato, "pontuacao": pontuacao, "evidencias": evidencias})

    resultados.sort(key=lambda r: (-r["pontuacao"], normalizar_busca(r["candidato"].nome)))
    return resultados
