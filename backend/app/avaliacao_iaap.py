"""Régua única e auditável para compatibilidade candidato x vaga."""

import json
import math
from typing import Any

from fastapi import HTTPException


CRITERIOS_IAAP = ("indispensaveis", "desejaveis", "formacao", "experiencia", "localizacao")
PESOS_IAAP_PADRAO = {
    "indispensaveis": 40.0,
    "desejaveis": 20.0,
    "formacao": 15.0,
    "experiencia": 15.0,
    "localizacao": 10.0,
}


def pesos_da_entidade(entidade: Any) -> dict[str, float]:
    return {
        criterio: float(getattr(entidade, f"peso_{criterio}", PESOS_IAAP_PADRAO[criterio]))
        for criterio in CRITERIOS_IAAP
    }


def validar_configuracao_avaliacao(dados: dict, atual: Any = None) -> None:
    pesos = {}
    for criterio in CRITERIOS_IAAP:
        chave = f"peso_{criterio}"
        valor = dados.get(chave, getattr(atual, chave, PESOS_IAAP_PADRAO[criterio]))
        try:
            valor = float(valor)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"Peso inválido para {criterio}.")
        if not math.isfinite(valor) or valor < 0 or valor > 100:
            raise HTTPException(status_code=400, detail="Cada peso IAAP deve estar entre 0 e 100.")
        pesos[criterio] = valor
    if abs(sum(pesos.values()) - 100) > 0.01:
        raise HTTPException(status_code=400, detail="A soma dos pesos da avaliação IAAP deve ser 100%.")
    nota = dados.get("nota_minima_iaap", getattr(atual, "nota_minima_iaap", 55))
    if nota is None or int(nota) < 0 or int(nota) > 100:
        raise HTTPException(status_code=400, detail="A nota mínima IAAP deve estar entre 0 e 100.")


def configuracao_da_vaga(vaga: Any) -> dict:
    return {
        "pesos": pesos_da_entidade(vaga),
        "nota_minima": int(vaga.nota_minima_iaap),
        "requisitos_eliminatorios": vaga.requisitos_eliminatorios or "",
        "versao": int(vaga.avaliacao_iaap_versao or 1),
        "contexto": {
            "descricao": vaga.descricao or "",
            "requisitos_indispensaveis": vaga.requisitos_indispensaveis or "",
            "requisitos_desejaveis": vaga.requisitos_desejaveis or "",
            "localizacao": vaga.localizacao or "",
            "horario_trabalho": vaga.horario_trabalho or "",
        },
    }


def calcular_resultado(vaga: Any, item: dict) -> dict:
    """Calcula no backend; a IA apenas atribui notas e relata evidências."""
    criterios_recebidos = item.get("criterios")
    if isinstance(criterios_recebidos, dict):
        criterios = {
            criterio: max(0, min(100, int(criterios_recebidos.get(criterio, 0))))
            for criterio in CRITERIOS_IAAP
        }
    else:
        # Compatibilidade com respostas históricas/modelos em transição.
        nota_legada = max(0, min(100, int(item.get("pontuacao", 0))))
        criterios = {criterio: nota_legada for criterio in CRITERIOS_IAAP}
    pesos = pesos_da_entidade(vaga)
    pontuacao = round(sum(criterios[c] * pesos[c] for c in CRITERIOS_IAAP) / 100)
    tem_eliminatorios = bool((vaga.requisitos_eliminatorios or "").strip())
    valor_eliminatorios = item.get("eliminatorios_atendidos")
    eliminatorios_atendidos = True if not tem_eliminatorios else (
        valor_eliminatorios if isinstance(valor_eliminatorios, bool) else False
    )
    motivos = item.get("motivos_eliminacao") or []
    if not isinstance(motivos, list):
        motivos = [str(motivos)]
    if not eliminatorios_atendidos and not motivos:
        motivos = ["Requisito eliminatório não comprovado no currículo."]
    elegivel = eliminatorios_atendidos and pontuacao >= int(vaga.nota_minima_iaap)
    return {
        "criterios": criterios,
        "pontuacao": pontuacao,
        "elegivel": elegivel,
        "eliminatorios_atendidos": eliminatorios_atendidos,
        "motivos_eliminacao": [str(m).strip() for m in motivos if str(m).strip()],
        "configuracao": configuracao_da_vaga(vaga),
    }


def serializar_configuracao(vaga: Any) -> str:
    return json.dumps(configuracao_da_vaga(vaga), ensure_ascii=False, sort_keys=True)
