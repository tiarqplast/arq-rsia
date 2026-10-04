"""Detecta se um candidato já trabalhou na Arqplast, para o Pipeline alertar o
recrutador.

Só procurar o nome da empresa não basta: currículos citam a Arqplast também em
cartas de apresentação ("meu objetivo na Arqplast é..."). Por isso, quando há
menção, a IAAP lê apenas os trechos em volta dela e decide se descrevem uma
experiência de trabalho. Sem menção, não há chamada à IA.
"""
import json
import os
import re
from typing import Optional

from .config import CURRICULOS_DIR
from .database import SessionLocal
from .ia_utils import extrair_texto_curriculo
from .llm_gateway import gerar_texto_llm, modo_llm_tarefa, tarefa_versionada
from .models import Candidato

PADRAO_EMPRESA = re.compile(r"\barq[\s.\-]*pl[aá]st\w*", re.IGNORECASE)
RAIO_TRECHO = 150


def trechos_com_mencao(texto: str) -> list[str]:
    trechos = []
    for mencao in PADRAO_EMPRESA.finditer(texto or ""):
        inicio, fim = max(0, mencao.start() - RAIO_TRECHO), mencao.end() + RAIO_TRECHO
        trecho = " ".join(texto[inicio:fim].split())
        if trecho not in trechos:
            trechos.append(trecho)
    return trechos


def _montar_prompt(trechos: list[str]) -> str:
    numerados = "\n".join(f"{i}. \"{t}\"" for i, t in enumerate(trechos, start=1))
    return (
        "Os trechos abaixo foram retirados do currículo de um candidato a uma vaga "
        "na empresa Arqplast. Decida se algum deles indica que o candidato JÁ "
        "TRABALHOU na Arqplast (emprego, estágio ou prestação de serviço). Uma "
        "carta de apresentação ou objetivo profissional dirigido à Arqplast "
        "(ex.: \"quero contribuir com a Arqplast\") NÃO conta como ter trabalhado.\n\n"
        f"{numerados}\n\n"
        "Responda ESTRITAMENTE em JSON, sem texto fora dele: "
        '{"trabalhou_na_empresa": true ou false, "trecho_numero": <número do trecho '
        'que comprova, ou null>}'
    )


def _extrair_resposta(texto: str) -> dict:
    limpo = texto.strip().replace("```json", "").replace("```", "").strip()
    inicio, fim = limpo.find("{"), limpo.rfind("}")
    if inicio == -1 or fim <= inicio:
        raise ValueError("A resposta não contém um objeto JSON.")
    dados = json.loads(limpo[inicio : fim + 1])
    if not isinstance(dados, dict) or not isinstance(dados.get("trabalhou_na_empresa"), bool):
        raise ValueError("A resposta não respeitou o contrato esperado.")
    return dados


def verificar(ultima_empresa: Optional[str], texto_curriculo: str, modo: Optional[str] = None) -> tuple[str, Optional[str]]:
    """Devolve ("sim", trecho de evidência) ou ("nao", None)."""
    if ultima_empresa and PADRAO_EMPRESA.search(ultima_empresa):
        return "sim", f"Última empresa informada: {ultima_empresa.strip()}"
    trechos = trechos_com_mencao(texto_curriculo)
    if not trechos:
        return "nao", None
    resultado = gerar_texto_llm(
        _montar_prompt(trechos),
        modo=modo,
        num_predict=60,
        temperature=0.0,
        tarefa=tarefa_versionada("candidatos.passagem-empresa"),
        validar=_extrair_resposta,
        json_estruturado=True,
    )
    dados = _extrair_resposta(resultado.texto)
    if not dados["trabalhou_na_empresa"]:
        return "nao", None
    numero = dados.get("trecho_numero")
    indice = numero - 1 if isinstance(numero, int) and 1 <= numero <= len(trechos) else 0
    return "sim", trechos[indice]


def atualizar_passagem_empresa(candidato_id: int) -> None:
    """Recalcula e grava o resultado. Chamado em segundo plano após salvar o
    currículo ou a última empresa; se a IA falhar, deixa como "não
    verificado" para uma nova tentativa (scripts/verificar_passagem_empresa.py)."""
    sessao = SessionLocal()
    try:
        candidato = sessao.get(Candidato, candidato_id)
        if not candidato:
            return
        texto = ""
        if candidato.curriculo_arquivo:
            texto = extrair_texto_curriculo(os.path.join(CURRICULOS_DIR, candidato.curriculo_arquivo))
        candidato.passagem_empresa, candidato.passagem_empresa_trecho = verificar(
            candidato.ultima_empresa, texto, modo=modo_llm_tarefa(sessao, "candidatos.passagem-empresa"))
        sessao.commit()
    except Exception as erro:
        sessao.rollback()
        print(f"[passagem-empresa] candidato {candidato_id}: não foi possível verificar ({getattr(erro, 'detail', erro)})")
    finally:
        sessao.close()
