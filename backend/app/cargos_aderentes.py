import json
import re
import unicodedata
from typing import Any


MAX_CARGOS_ADERENTES = 5
MAX_CARACTERES_CARGO = 80


def _chave_normalizada(valor: str) -> str:
    sem_acentos = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode("ascii")
    return sem_acentos.casefold()


def normalizar_cargos_aderentes(valor: Any) -> list[str]:
    """Normaliza a lista produzida pelo modelo sem inventar ou agrupar cargos.

    Aceita também o JSON persistido no banco. Entradas inválidas resultam em
    lista vazia para que cadastros antigos continuem legíveis.
    """
    if valor is None:
        return []
    if isinstance(valor, str):
        texto = valor.strip()
        if not texto:
            return []
        try:
            valor = json.loads(texto)
        except (json.JSONDecodeError, TypeError):
            return []
    if not isinstance(valor, list):
        return []

    resultado: list[str] = []
    vistos: set[str] = set()
    for item in valor:
        if not isinstance(item, str):
            continue
        cargo = re.sub(r"\s+", " ", item).strip(" \t\r\n,;.-")[:MAX_CARACTERES_CARGO]
        chave = _chave_normalizada(cargo)
        if not cargo or chave in vistos:
            continue
        vistos.add(chave)
        resultado.append(cargo)
        if len(resultado) == MAX_CARGOS_ADERENTES:
            break
    return resultado


def serializar_cargos_aderentes(valor: Any) -> str | None:
    cargos = normalizar_cargos_aderentes(valor)
    return json.dumps(cargos, ensure_ascii=False) if cargos else None


_PALAVRAS_NEUTRAS = {
    "a", "as", "da", "das", "de", "do", "dos", "e", "em", "o", "os",
}


def pontuar_aderencia_cargo(titulo_vaga: str, cargo: str) -> int:
    """Compara títulos profissionais sem usar dados da vaga como currículo.

    A pontuação serve apenas para recuperar candidatos do Banco de Talentos;
    a compatibilidade completa continua sendo calculada no Pipeline.
    """
    titulo = _chave_normalizada(re.sub(r"[^\w\s]", " ", titulo_vaga or ""))
    sugestao = _chave_normalizada(re.sub(r"[^\w\s]", " ", cargo or ""))
    titulo = re.sub(r"\s+", " ", titulo).strip()
    sugestao = re.sub(r"\s+", " ", sugestao).strip()
    if not titulo or not sugestao:
        return 0
    if titulo == sugestao:
        return 100
    if titulo in sugestao or sugestao in titulo:
        return 85

    tokens_titulo = {parte for parte in titulo.split() if parte not in _PALAVRAS_NEUTRAS}
    tokens_sugestao = {parte for parte in sugestao.split() if parte not in _PALAVRAS_NEUTRAS}
    uniao = tokens_titulo | tokens_sugestao
    if not uniao:
        return 0
    return round(len(tokens_titulo & tokens_sugestao) / len(uniao) * 100)
