import app.routers.sistema as sistema_router
from app.models import AuditoriaEvento

NOME = "arq-rsia-20260924-051507.dump"


def _backups_em(monkeypatch, tmp_path):
    pasta = tmp_path / "backups"
    pasta.mkdir()
    monkeypatch.setattr(sistema_router, "BACKUPS_DIR", pasta)
    return pasta


def test_admin_baixa_backup_e_download_fica_na_auditoria(client, db_session, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    (_backups_em(monkeypatch, tmp_path) / NOME).write_bytes(b"conteudo-do-dump")
    admin = criar_recrutador()

    resposta = client.get(f"/api/sistema/backups/{NOME}/download", headers=token_recrutador(admin))

    assert resposta.status_code == 200
    assert resposta.content == b"conteudo-do-dump"
    assert NOME in resposta.headers["content-disposition"]
    evento = db_session.query(AuditoriaEvento).filter_by(acao="baixou backup").one()
    assert NOME in evento.descricao
    assert evento.responsavel == admin.nome


def test_nao_admin_nao_baixa_backup(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    (_backups_em(monkeypatch, tmp_path) / NOME).write_bytes(b"conteudo-do-dump")
    recrutador = criar_recrutador(perfil="recrutador")

    resposta = client.get(f"/api/sistema/backups/{NOME}/download", headers=token_recrutador(recrutador))

    assert resposta.status_code == 403


def test_download_recusa_nome_fora_do_padrao(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    (pasta / "outro-arquivo.dump").write_bytes(b"x")

    resposta = client.get("/api/sistema/backups/outro-arquivo.dump/download", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 400


def test_download_de_backup_inexistente_retorna_404(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    _backups_em(monkeypatch, tmp_path)

    resposta = client.get(f"/api/sistema/backups/{NOME}/download", headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 404
