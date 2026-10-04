"""Índice da busca inteligente do Banco de Talentos (app/busca_talentos.py).

Procurar o nome de uma empresa no texto do currículo gera falsos positivos:
"São Bernardo" aparece em endereços ("São Bernardo do Campo") e em
faculdades, "Jaguar" em "Jaguariaíva". Por isso a IAAP lê o currículo uma
vez, logo após ele ser salvo, e devolve só as experiências profissionais
(empresa, cargo, cidade, período). A busca compara com essa lista; o texto
normalizado fica guardado para menções avulsas (evidência "fraca").
"""
import json
import os
import re
import unicodedata
from datetime import datetime
from typing import Optional

from .config import CURRICULOS_DIR
from .database import SessionLocal
from .ia_utils import CURRICULO_TEXTO_LIMITE, extrair_texto_curriculo
from .llm_gateway import gerar_texto_llm, modo_llm_tarefa, tarefa_versionada
from .models import Candidato, CandidatoExperiencia

MAXIMO_EXPERIENCIAS = 30
LIMITE_TEXTO_PROMPT = 12000


def normalizar_busca(texto: Optional[str]) -> str:
    """Minúsculo, sem acento, pontuação virando espaço e espaços colapsados."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", texto).split())


def _montar_prompt(texto: str) -> str:
    return (
        "Abaixo está o texto de um currículo. Liste TODAS as experiências "
        "profissionais (empregos, estágios, prestação de serviço), da mais "
        "recente para a mais antiga. NÃO inclua escolas, faculdades, cursos, "
        "endereços nem referências pessoais. Use o nome da empresa como está "
        "escrito no currículo.\n\n"
        f"\"\"\"\n{texto[:LIMITE_TEXTO_PROMPT]}\n\"\"\"\n\n"
        "Responda ESTRITAMENTE em JSON, sem texto fora dele: "
        '{"experiencias": [{"empresa": "...", "cargo": "... ou null", '
        '"cidade": "... ou null", "inicio": "MM/AAAA, AAAA ou null", '
        '"fim": "MM/AAAA, AAAA, \\"atual\\" ou null"}]}'
    )


def _texto_opcional(valor) -> Optional[str]:
    if valor is None:
        return None
    texto = " ".join(str(valor).split())
    return texto if texto and texto.lower() not in {"null", "none", "-"} else None


def extrair_resposta(texto: str) -> list[dict]:
    limpo = texto.strip().replace("```json", "").replace("```", "").strip()
    inicio, fim = limpo.find("{"), limpo.rfind("}")
    if inicio == -1 or fim <= inicio:
        raise ValueError("A resposta não contém um objeto JSON.")
    dados = json.loads(limpo[inicio : fim + 1])
    if not isinstance(dados, dict) or not isinstance(dados.get("experiencias"), list):
        raise ValueError("A resposta não respeitou o contrato esperado.")
    experiencias = []
    for item in dados["experiencias"]:
        if not isinstance(item, dict):
            continue
        empresa = _texto_opcional(item.get("empresa"))
        if not empresa or not normalizar_busca(empresa):
            continue
        experiencias.append({
            "empresa": empresa[:200],
            "cargo": (_texto_opcional(item.get("cargo")) or "")[:200] or None,
            "cidade": (_texto_opcional(item.get("cidade")) or "")[:120] or None,
            "inicio": (_texto_opcional(item.get("inicio")) or "")[:20] or None,
            "fim": (_texto_opcional(item.get("fim")) or "")[:20] or None,
        })
    return experiencias[:MAXIMO_EXPERIENCIAS]


def extrair_experiencias(texto_curriculo: str, modo: Optional[str] = None) -> list[dict]:
    if not (texto_curriculo or "").strip():
        return []
    resultado = gerar_texto_llm(
        _montar_prompt(texto_curriculo),
        modo=modo,
        num_ctx=8192,
        num_predict=1500,
        temperature=0.0,
        tarefa=tarefa_versionada("candidatos.experiencias"),
        validar=extrair_resposta,
        json_estruturado=True,
    )
    return extrair_resposta(resultado.texto)


def _ler_curriculo(candidato: Candidato) -> str:
    if not candidato.curriculo_arquivo:
        return ""
    try:
        return extrair_texto_curriculo(os.path.join(CURRICULOS_DIR, candidato.curriculo_arquivo), limite=None)
    except Exception as erro:  # .doc, imagem digitalizada, arquivo ausente
        print(f"[perfil-profissional] candidato {candidato.id}: currículo sem texto legível ({getattr(erro, 'detail', erro)})")
        return ""


def indexar_candidato(candidato_id: int) -> None:
    """Recalcula o índice do candidato. Chamado em segundo plano após salvar
    o currículo; se a IA falhar, o texto já fica disponível para a busca e
    perfil_indexado_em continua NULL para nova tentativa
    (scripts/indexar_perfis.py)."""
    sessao = SessionLocal()
    try:
        candidato = sessao.get(Candidato, candidato_id)
        if not candidato:
            return
        texto = _ler_curriculo(candidato)
        candidato.curriculo_texto = normalizar_busca(texto) or None
        candidato.perfil_indexado_em = None
        sessao.query(CandidatoExperiencia).filter(CandidatoExperiencia.candidato_id == candidato_id).delete(
            synchronize_session=False)
        sessao.commit()

        experiencias = extrair_experiencias(texto, modo=modo_llm_tarefa(sessao, "candidatos.experiencias"))
        for ordem, experiencia in enumerate(experiencias):
            sessao.add(CandidatoExperiencia(
                candidato_id=candidato_id,
                empresa_normalizada=normalizar_busca(experiencia["empresa"]),
                ordem=ordem,
                **experiencia,
            ))
        candidato.perfil_indexado_em = datetime.utcnow()
        sessao.commit()
    except Exception as erro:
        sessao.rollback()
        print(f"[perfil-profissional] candidato {candidato_id}: não foi possível indexar ({getattr(erro, 'detail', erro)})")
    finally:
        sessao.close()


def curriculo_para_analise(sessao, candidato: Candidato) -> str:
    """Texto do currículo para as análises de compatibilidade (Pipeline e
    sugestão de vagas). O prompt só leva os primeiros CURRICULO_TEXTO_LIMITE
    caracteres, por causa do servidor Ollama sem GPU; quando o currículo é
    maior, acrescenta as experiências já extraídas do texto inteiro, para a
    IAAP não avaliar "experiência" sem as empresas que ficaram no corte.
    Levanta o mesmo erro de extrair_texto_curriculo se não houver texto."""
    texto = extrair_texto_curriculo(os.path.join(CURRICULOS_DIR, candidato.curriculo_arquivo), limite=None)
    if len(texto) <= CURRICULO_TEXTO_LIMITE:
        return texto
    partes = [texto[:CURRICULO_TEXTO_LIMITE], "[...texto do currículo cortado aqui...]"]
    experiencias = (
        sessao.query(CandidatoExperiencia)
        .filter(CandidatoExperiencia.candidato_id == candidato.id)
        .order_by(CandidatoExperiencia.ordem)
        .all()
    )
    if experiencias:
        partes.append("Experiências profissionais extraídas do currículo completo:")
        for exp in experiencias:
            periodo = " a ".join(p for p in (exp.inicio, exp.fim) if p)
            detalhes = ", ".join(p for p in (exp.cidade, periodo) if p)
            partes.append(f"- {exp.cargo or 'cargo não informado'} — {exp.empresa}" + (f" ({detalhes})" if detalhes else ""))
    return "\n".join(partes)
