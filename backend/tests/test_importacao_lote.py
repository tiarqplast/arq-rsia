"""Importação em lote com o Claude como motor (scripts/importar_lote_curriculos.py)."""
import importlib.util
import json
import os
import sys

import pytest

from app.models import AuditoriaEvento, Candidato, Candidatura, CandidatoExperiencia, SugestaoVagaIAAP

CAMINHO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "importar_lote_curriculos.py")
CADASTRO = {
    "nome": "JOAO DE SOUZA", "email": "Joao@Gmail.com", "cpf": "", "genero": "masculino", "pais": "Brasil",
    "nascimento": "|22/05/1980", "telefone": "", "cep": "", "estado": "SP", "cidade": "Itu", "estado_civil": "Casado",
    "formacao": "Ensino Superior completo", "ultimo_cargo": "Gerente de Produção", "pcd": "", "possui_filhos": "|Mais de 1",
    "pretensao_salarial": "", "ultima_empresa": "Tigre", "ultimo_salario": "", "cargos_aderentes": ["Gerente de Produção"],
}


@pytest.fixture()
def script(client, db_session, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    spec = importlib.util.spec_from_file_location("importar_lote_curriculos", CAMINHO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    monkeypatch.setattr(modulo, "SessionLocal", sessionmaker(bind=db_session.bind, autoflush=False))
    return modulo


def _lote(tmp_path, itens, compats=()):
    origem, trabalho = tmp_path / "pdfs", tmp_path / "trabalho"
    for pasta in (origem, trabalho / "textos", trabalho / "resultados"):
        pasta.mkdir(parents=True)
    for item in itens:
        (origem / item["arquivo"]).write_bytes(b"%PDF-1.4 curriculo")
        (trabalho / "textos" / (item["arquivo"] + ".txt")).write_text("Experiência: Tigre, Arqplast.")
    (trabalho / "resultados" / "cadastro_lote_00.jsonl").write_text("\n".join(json.dumps(i) for i in itens))
    (trabalho / "resultados" / "compat_lote_00.jsonl").write_text("\n".join(json.dumps(c) for c in compats))
    return str(trabalho), str(origem)


def _rodar(script, monkeypatch, *argumentos):
    monkeypatch.setattr(sys, "argv", ["importar_lote_curriculos.py", *argumentos])
    return script.main()


def _item(arquivo="joao.pdf", **extra):
    return {"arquivo": arquivo, "cadastro": dict(CADASTRO), "trabalhou_na_arqplast": True,
            "trecho_arqplast": "Arqplast (injeção) 2015-2018",
            "experiencias": [{"empresa": "Tigre S.A.", "cargo": "Gerente de Produção", "cidade": None, "inicio": "2019", "fim": "atual"}],
            **extra}


def test_lote_grava_pelo_caminho_do_sistema_e_inscreve_elegiveis(script, monkeypatch, tmp_path, db_session, criar_vaga):
    vaga = criar_vaga(status="publicada")
    avaliacao = {"vaga_id": vaga.id, "criterios": {"indispensaveis": 90, "desejaveis": 80, "formacao": 100, "experiencia": 90, "localizacao": 100},
                 "eliminatorios_atendidos": True, "motivos_eliminacao": [], "justificativa": "Boa aderência",
                 "pontos_fortes": ["Gestão"], "pontos_atencao": []}
    trabalho, origem = _lote(tmp_path, [_item()], [{"arquivo": "joao.pdf", "avaliacoes": [avaliacao]}])

    assert _rodar(script, monkeypatch, "--trabalho", trabalho, "--origem", origem) == 0
    assert db_session.query(Candidato).count() == 0  # simulação não grava

    assert _rodar(script, monkeypatch, "--trabalho", trabalho, "--origem", origem, "--gravar", "--inscrever-elegiveis") == 0

    db_session.expire_all()
    candidato = db_session.query(Candidato).one()
    # Mesma normalização da importação do sistema ("|" removido, opções canônicas).
    assert (candidato.nome, candidato.email, candidato.nascimento, candidato.possui_filhos, candidato.estado_civil) == (
        "Joao de Souza", "joao@gmail.com", "22/05/1980", "Mais de 1", "Casado(a)")
    assert (candidato.origem, candidato.passagem_empresa) == ("lote", "sim")
    assert candidato.perfil_indexado_em is not None
    assert db_session.query(CandidatoExperiencia).one().empresa_normalizada == "tigre s a"
    sugestao = db_session.query(SugestaoVagaIAAP).one()
    assert sugestao.status == "aceita" and sugestao.criterios_pontuacoes  # notas por critério gravadas
    assert db_session.query(Candidatura).one().status == "inscritos"
    assert db_session.query(AuditoriaEvento).filter(AuditoriaEvento.responsavel == "Importação em lote (Claude)").count() == 2


def test_candidato_existente_e_pulado(script, monkeypatch, tmp_path, db_session, criar_candidato):
    criar_candidato(email="joao@gmail.com")
    trabalho, origem = _lote(tmp_path, [_item()])

    assert _rodar(script, monkeypatch, "--trabalho", trabalho, "--origem", origem, "--gravar") == 0

    assert db_session.query(Candidato).count() == 1
    relatorio = json.load(open(os.path.join(trabalho, "relatorio_importacao.json")))
    assert "já cadastrado" in relatorio["pulados"][0]["motivo"]


def test_resultado_fora_do_formato_bloqueia_tudo(script, monkeypatch, tmp_path, db_session, capsys):
    trabalho, origem = _lote(tmp_path, [_item(), _item("maria.pdf", trabalhou_na_arqplast="talvez")])

    assert _rodar(script, monkeypatch, "--trabalho", trabalho, "--origem", origem, "--gravar") == 1

    assert db_session.query(Candidato).count() == 0
    assert "trabalhou_na_arqplast" in capsys.readouterr().out
