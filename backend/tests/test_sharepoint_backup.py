"""Cópia dos backups e dos currículos no SharePoint (app/sharepoint_backup.py).
O SharePoint é um dicionário em memória; nenhuma chamada real ao Graph."""
from datetime import datetime

import pytest

import app.sharepoint_backup as sp


@pytest.fixture()
def nuvem(monkeypatch, tmp_path, db_session):
    from sqlalchemy.orm import sessionmaker

    backups, curriculos = tmp_path / "backups", tmp_path / "curriculos"
    backups.mkdir()
    curriculos.mkdir()
    remoto = {"banco": {}, "curriculos": {}}
    enviados = []

    monkeypatch.setattr(sp, "BACKUPS_DIR", str(backups))
    monkeypatch.setattr(sp.config, "CURRICULOS_DIR", str(curriculos))
    monkeypatch.setattr(sp.config, "SHAREPOINT_RETENCAO_BANCO_DIAS", 90)
    monkeypatch.setattr(sp, "SessionLocal", sessionmaker(bind=db_session.bind, autoflush=False))
    monkeypatch.setattr(sp, "configurado", lambda: True)
    monkeypatch.setattr(sp, "localizar_destino", lambda: ("drive", "raiz"))
    monkeypatch.setattr(sp, "subpasta", lambda drive, pai, nome: nome)
    monkeypatch.setattr(sp, "listar_arquivos", lambda drive, pasta: {
        nome: {"id": f"{pasta}/{nome}", "size": len(dados)} for nome, dados in remoto[pasta].items()})

    def enviar(drive, pasta, nome, caminho):
        remoto[pasta][nome] = caminho.read_bytes()
        enviados.append((pasta, nome))

    def apagar(drive, item_id):
        pasta, nome = item_id.split("/", 1)
        del remoto[pasta][nome]

    monkeypatch.setattr(sp, "enviar", enviar)
    monkeypatch.setattr(sp, "apagar", apagar)
    return {"backups": backups, "curriculos": curriculos, "remoto": remoto, "enviados": enviados}


def test_envia_backups_novos_e_espelha_curriculos(nuvem, db_session):
    (nuvem["backups"] / "arq-rsia-20261002-051507.dump").write_bytes(b"dump")
    (nuvem["backups"] / "pre_limpeza_20260917.dump").write_bytes(b"avulso")  # só os diários vão
    (nuvem["curriculos"] / "a.pdf").write_bytes(b"cv a")
    nuvem["remoto"]["curriculos"]["removido.pdf"] = b"antigo"  # saiu do sistema

    resultado = sp.sincronizar()

    assert resultado["erro"] is None
    assert set(nuvem["remoto"]["banco"]) == {"arq-rsia-20261002-051507.dump"}
    assert set(nuvem["remoto"]["curriculos"]) == {"a.pdf"}
    assert resultado["curriculos"] == {"enviados": 1, "removidos": 1, "total": 1}
    assert sp.ultimo_envio(db_session)["banco"]["enviados"] == 1


def test_segunda_rodada_so_envia_o_que_mudou(nuvem):
    (nuvem["curriculos"] / "a.pdf").write_bytes(b"cv a")
    (nuvem["curriculos"] / "b.pdf").write_bytes(b"cv b")
    sp.sincronizar()
    nuvem["enviados"].clear()
    (nuvem["curriculos"] / "b.pdf").write_bytes(b"cv b atualizado")

    sp.sincronizar()

    assert nuvem["enviados"] == [("curriculos", "b.pdf")]


def test_apaga_backups_do_sharepoint_alem_da_retencao(nuvem):
    nuvem["remoto"]["banco"]["arq-rsia-20260601-051500.dump"] = b"velho"
    nuvem["remoto"]["banco"]["arq-rsia-20260920-051500.dump"] = b"recente"

    resultado = sp.sincronizar_banco("drive", "banco", agora=datetime(2026, 10, 2))

    assert set(nuvem["remoto"]["banco"]) == {"arq-rsia-20260920-051500.dump"}
    assert resultado["removidos"] == 1


def test_falha_do_graph_fica_registrada(nuvem, monkeypatch, db_session):
    def negar():
        raise sp.graph.GraphError("Sem permissão no SharePoint", 403)

    monkeypatch.setattr(sp, "localizar_destino", negar)

    resultado = sp.sincronizar()

    assert "Sem permissão" in resultado["erro"]
    assert "Sem permissão" in sp.ultimo_envio(db_session)["erro"]


def test_status_e_envio_manual_so_para_admin(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("comum", banco_talentos="editar")
    comum = token_recrutador(criar_recrutador(email="c@teste.com", perfil="comum"))
    admin = token_recrutador(criar_recrutador())

    assert client.get("/api/sistema/sharepoint", headers=comum).status_code == 403
    assert client.post("/api/sistema/sharepoint/enviar", headers=comum).status_code == 403
    assert client.get("/api/sistema/sharepoint", headers=admin).json()["configurado"] is False
