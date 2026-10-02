"""Agendamento do backup automático (app/backup_agendamento.py, rotas em
routers/sistema.py e o alerta de backup atrasado)."""
import os
from datetime import datetime, timedelta

import pytest

from app import alertas, backup, backup_agendamento as ag
from app.models import Alerta, AuditoriaEvento

SEXTA_10H = datetime(2026, 10, 2, 10, 0)  # sexta-feira, horário local


def _cfg(**extra):
    return {**ag.padrao(), **extra}


def test_ultimo_e_proximos_horarios_respeitam_dias_e_horarios():
    cfg = _cfg(dias=[0, 2, 4], horarios=["02:15", "14:00"])  # seg, qua, sex

    assert ag.ultimo_horario_previsto(cfg, SEXTA_10H) == datetime(2026, 10, 2, 2, 15)
    assert ag.proximas_execucoes(cfg, 3, SEXTA_10H) == [
        datetime(2026, 10, 2, 14, 0), datetime(2026, 10, 5, 2, 15), datetime(2026, 10, 5, 14, 0),
    ]
    assert ag.ultimo_horario_previsto(_cfg(habilitado=False), SEXTA_10H) is None


def test_deve_executar_uma_vez_por_horario(db_session):
    ag.salvar(db_session, _cfg(horarios=["02:15"]), "Admin")
    ag.registrar_execucao(db_session, datetime(2026, 10, 1, 2, 15))
    db_session.commit()

    assert ag.deve_executar(db_session, SEXTA_10H) == datetime(2026, 10, 2, 2, 15)  # perdido: executa
    ag.registrar_execucao(db_session, datetime(2026, 10, 2, 10, 0))
    assert ag.deve_executar(db_session, SEXTA_10H) is None


def test_sem_registro_usa_o_backup_mais_recente_para_nao_duplicar(db_session, tmp_path, monkeypatch):
    pasta = tmp_path / "backups"
    pasta.mkdir()
    monkeypatch.setattr(backup, "DESTINO", pasta)
    arquivo = pasta / "arq-rsia-20261002-051507.dump"
    arquivo.write_bytes(b"x")
    instante = (datetime(2026, 10, 2, 2, 15, 7) + timedelta(hours=3)).timestamp() - (datetime.now() - datetime.utcnow()).total_seconds()
    os.utime(arquivo, (instante, instante))

    assert ag.deve_executar(db_session, SEXTA_10H) is None


@pytest.mark.parametrize("dados, mensagem", [
    ({"habilitado": True, "dias": [], "horarios": ["02:15"], "retencao_dias": 30}, "ao menos um dia"),
    ({"habilitado": True, "dias": [0], "horarios": ["25:00"], "retencao_dias": 30}, "Horário inválido"),
    ({"habilitado": True, "dias": [0], "horarios": ["02:15"], "retencao_dias": 45}, "Retenção inválida"),
])
def test_validacao(dados, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        ag.validar(**dados)


def test_rotas_so_para_admin_e_auditoria(client, db_session, criar_recrutador, token_recrutador):
    admin = token_recrutador(criar_recrutador())
    recrutador = token_recrutador(criar_recrutador(email="rec@teste.com", perfil="recrutador"))
    payload = {"habilitado": True, "dias": [0, 1, 2, 3, 4], "horarios": ["23:30", "12:00"], "retencao_dias": 60}

    assert client.get("/api/sistema/backups/agendamento", headers=recrutador).status_code == 403
    assert client.put("/api/sistema/backups/agendamento", json=payload, headers=recrutador).status_code == 403
    padrao = client.get("/api/sistema/backups/agendamento", headers=admin).json()
    assert (padrao["horarios"], padrao["dias"]) == (["02:15"], list(range(7)))

    salvo = client.put("/api/sistema/backups/agendamento", json=payload, headers=admin).json()

    assert (salvo["horarios"], salvo["retencao_dias"]) == (["12:00", "23:30"], 60)
    assert len(salvo["proximas_execucoes"]) == 3
    assert client.put("/api/sistema/backups/agendamento", json={**payload, "horarios": []}, headers=admin).status_code == 400
    evento = db_session.query(AuditoriaEvento).filter_by(acao="alterou agendamento de backup").one()
    assert "Segunda, Terça, Quarta, Quinta, Sexta" in evento.descricao and "60 dias" in evento.descricao


def test_alerta_de_backup_atrasado_segue_o_agendamento(db_session, tmp_path, monkeypatch):
    pasta = tmp_path / "backups"
    pasta.mkdir()
    monkeypatch.setattr(backup, "DESTINO", pasta)
    antigo = pasta / "arq-rsia-20260925-051500.dump"
    antigo.write_bytes(b"x")
    os.utime(antigo, ((datetime.now() - timedelta(days=3)).timestamp(),) * 2)

    # Semanal no dia de amanhã: o horário anterior foi há 6 dias e o backup de
    # 3 dias o atende — no diário antigo (26 h) isso viraria alerta falso.
    hoje = ag.agora_local()
    ag.salvar(db_session, _cfg(dias=[(hoje.weekday() + 1) % 7], horarios=["02:15"]), "Admin")
    db_session.commit()
    alertas.verificar_pendencias(db_session, forcar=True)
    assert db_session.query(Alerta).count() == 0

    ag.salvar(db_session, _cfg(dias=list(range(7)), horarios=[(hoje - timedelta(hours=3)).strftime("%H:%M")]), "Admin")
    db_session.commit()
    alertas.verificar_pendencias(db_session, forcar=True)
    assert db_session.query(Alerta).one().titulo == "O backup agendado não foi gerado"
