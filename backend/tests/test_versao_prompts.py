"""Trava de versionamento dos prompts da IAAP.

tests/hashes_prompts_iaap.json guarda o hash de cada versão já publicada
("tarefa.vN": hash). Mudou o código que monta um prompt: suba "versao" da
tarefa em llm_gateway.TAREFAS_IAAP e acrescente a nova linha ao arquivo,
mantendo as antigas como histórico — assim execucoes_llm separa o antes e o
depois."""

import json
import pathlib
import re

from app import llm_gateway

HASHES = pathlib.Path(__file__).with_name("hashes_prompts_iaap.json")
APP = pathlib.Path(__file__).resolve().parents[1] / "app"


def test_prompt_alterado_exige_nova_versao():
    publicados = json.loads(HASHES.read_text(encoding="utf-8"))
    problemas = []
    for chave, info in llm_gateway.TAREFAS_IAAP.items():
        registrada, atual = llm_gateway.tarefa_versionada(chave), llm_gateway.hash_prompt(chave)
        if registrada not in publicados:
            problemas.append(f'acrescente "{registrada}": "{atual}" em {HASHES.name}')
        elif publicados[registrada] != atual:
            problemas.append(
                f'o prompt de {chave} mudou: suba "versao" para {info["versao"] + 1} em TAREFAS_IAAP '
                f'e acrescente "{chave}.v{info["versao"] + 1}": "{atual}" em {HASHES.name}'
            )
    assert not problemas, "\n".join(problemas)


def test_chamadas_usam_a_versao_central():
    """Nome com ".vN" escrito à mão escaparia da trava acima."""
    literais = [
        f"{arquivo.relative_to(APP)}: {trecho}"
        for arquivo in APP.rglob("*.py")
        for trecho in re.findall(r'tarefa\s*=\s*"[^"]+\.v\d+"', arquivo.read_text(encoding="utf-8"))
    ]
    assert not literais, "use tarefa_versionada(...):\n" + "\n".join(literais)


def test_hash_ignora_comentarios_e_docstring(tmp_path, monkeypatch):
    def montar(texto):
        return f"Responda em JSON. {texto}"

    def montar_comentado(texto):
        """Docstring nova."""
        # comentário novo
        return f"Responda em JSON. {texto}"

    def montar_alterado(texto):
        return f"Responda SOMENTE em JSON. {texto}"

    fonte = llm_gateway._fonte_normalizada
    assert fonte(montar).replace("montar", "f") == fonte(montar_comentado).replace("montar_comentado", "f")
    assert fonte(montar).replace("montar", "f") != fonte(montar_alterado).replace("montar_alterado", "f")


def test_hash_inclui_constante_do_modulo(monkeypatch):
    from app.routers import candidatos

    antes = llm_gateway.hash_prompt("candidatos.sugestoes-vagas")
    monkeypatch.setattr(candidatos, "INSTRUCOES_SUGESTOES_VAGAS", candidatos.INSTRUCOES_SUGESTOES_VAGAS + " Seja breve.")
    llm_gateway.hash_prompt.cache_clear()
    try:
        assert llm_gateway.hash_prompt("candidatos.sugestoes-vagas") != antes
    finally:
        monkeypatch.undo()
        llm_gateway.hash_prompt.cache_clear()
