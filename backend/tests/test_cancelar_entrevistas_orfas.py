"""Script de correção que cancela entrevistas "agendadas" de candidatos que já
saíram da etapa Entrevista (ver scripts/cancelar_entrevistas_orfas.py)."""
import importlib.util
import os
import sys
from datetime import datetime, timedelta

from sqlalchemy.orm import sessionmaker

from app.models import AuditoriaEvento, Entrevista

_CAMINHO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "cancelar_entrevistas_orfas.py")


def _carregar_script():
    spec = importlib.util.spec_from_file_location("cancelar_entrevistas_orfas", _CAMINHO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_lista_sem_alterar_e_cancela_com_aplicar(db_session, criar_vaga, criar_candidato, criar_candidatura, monkeypatch, capsys):
    vaga = criar_vaga()
    reprovada = criar_candidatura(criar_candidato(nome="Reprovada"), vaga, status="reprovado")
    em_entrevista = criar_candidatura(criar_candidato(nome="Ativa"), vaga, status="entrevista")
    quando = datetime.utcnow() + timedelta(days=2)
    for candidatura in (reprovada, em_entrevista):
        db_session.add(Entrevista(candidatura_id=candidatura.id, data_hora=quando, entrevistador="RH", modalidade="presencial"))
    db_session.commit()

    script = _carregar_script()
    monkeypatch.setattr(script, "SessionLocal", sessionmaker(bind=db_session.bind))

    monkeypatch.setattr(sys, "argv", ["script"])
    script.main()
    saida = capsys.readouterr().out
    assert "1 entrevista(s)" in saida and "Reprovada" in saida and "Ativa" not in saida
    db_session.expire_all()
    assert {e.status for e in db_session.query(Entrevista)} == {"agendada"}

    monkeypatch.setattr(sys, "argv", ["script", "--aplicar"])
    script.main()
    db_session.expire_all()
    por_candidatura = {e.candidatura_id: e.status for e in db_session.query(Entrevista)}
    assert por_candidatura == {reprovada.id: "cancelada", em_entrevista.id: "agendada"}
    assert db_session.query(AuditoriaEvento).filter(AuditoriaEvento.acao == "cancelou entrevista").count() == 1
