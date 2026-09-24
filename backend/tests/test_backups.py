import subprocess

import app.routers.sistema as sistema_router
from app.models import AuditoriaEvento

NOME = "arq-rsia-20260924-051507.dump"
TOC_DESTE_SISTEMA = "\n".join(
    f"2{i}; 1259 1 TABLE public {tabela} arq_rsia_app" for i, tabela in enumerate(sistema_router.TABELAS_OBRIGATORIAS_BACKUP)
)


def _backups_em(monkeypatch, tmp_path):
    pasta = tmp_path / "backups"
    pasta.mkdir()
    monkeypatch.setattr(sistema_router, "BACKUPS_DIR", pasta)
    return pasta


def _pg_restore_simulado(monkeypatch, saida=TOC_DESTE_SISTEMA, codigo=0):
    """Os testes não dependem do PostgreSQL instalado: simula o `pg_restore --list`."""
    monkeypatch.setattr(sistema_router.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, codigo, stdout=saida, stderr=""))


def _importar(client, headers, nome=NOME, conteudo=b"PGDMP-conteudo"):
    return client.post("/api/sistema/backups/importar", headers=headers, files={"arquivo": (nome, conteudo, "application/octet-stream")})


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


def test_admin_importa_backup_que_passa_a_aparecer_na_lista(client, db_session, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch)
    admin = criar_recrutador()

    resposta = _importar(client, token_recrutador(admin))

    assert resposta.status_code == 201
    assert resposta.json()["nome"] == NOME
    assert (pasta / NOME).read_bytes() == b"PGDMP-conteudo"
    assert [b["nome"] for b in client.get("/api/sistema/backups", headers=token_recrutador(admin)).json()] == [NOME]
    evento = db_session.query(AuditoriaEvento).filter_by(acao="importou backup").one()
    assert NOME in evento.descricao and evento.responsavel == admin.nome


def test_arquivo_renomeado_ganha_nome_no_padrao_do_sistema(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch)

    resposta = _importar(client, token_recrutador(criar_recrutador()), nome="meu backup.dump")

    assert resposta.status_code == 201
    assert sistema_router.NOME_BACKUP_VALIDO.match(resposta.json()["nome"])
    assert (pasta / resposta.json()["nome"]).exists()


def test_arquivo_que_nao_e_backup_postgres_e_recusado_sem_deixar_resto(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch, saida="", codigo=1)

    resposta = _importar(client, token_recrutador(criar_recrutador()))

    assert resposta.status_code == 400
    assert list(pasta.iterdir()) == []


def test_backup_postgres_de_outro_sistema_e_recusado(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch, saida="21; 1259 1 TABLE public clientes dono\n22; 1259 1 TABLE public pedidos dono")

    resposta = _importar(client, token_recrutador(criar_recrutador()))

    assert resposta.status_code == 400
    assert "não deste sistema" in resposta.json()["detail"]
    assert list(pasta.iterdir()) == []


def test_importar_backup_com_nome_ja_existente_retorna_409(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    (pasta / NOME).write_bytes(b"original")
    _pg_restore_simulado(monkeypatch)

    resposta = _importar(client, token_recrutador(criar_recrutador()))

    assert resposta.status_code == 409
    assert (pasta / NOME).read_bytes() == b"original"


def test_importacao_recusa_extensao_diferente_de_dump(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch)

    resposta = _importar(client, token_recrutador(criar_recrutador()), nome="backup.sql")

    assert resposta.status_code == 400


def test_nao_admin_nao_importa_backup(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch)

    resposta = _importar(client, token_recrutador(criar_recrutador(perfil="recrutador")))

    assert resposta.status_code == 403
    assert list(pasta.iterdir()) == []


def test_dois_arquivos_renomeados_no_mesmo_segundo_nao_colidem(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    pasta = _backups_em(monkeypatch, tmp_path)
    _pg_restore_simulado(monkeypatch)
    headers = token_recrutador(criar_recrutador())

    primeiro = _importar(client, headers, nome="copia.dump", conteudo=b"um")
    segundo = _importar(client, headers, nome="copia.dump", conteudo=b"dois")

    assert primeiro.status_code == segundo.status_code == 201
    assert primeiro.json()["nome"] != segundo.json()["nome"]
    assert (pasta / segundo.json()["nome"]).read_bytes() == b"dois"


def test_arquivo_invalido_e_recusado_como_invalido_mesmo_com_nome_gerado_ocupado(client, criar_recrutador, token_recrutador, monkeypatch, tmp_path):
    _backups_em(monkeypatch, tmp_path)
    headers = token_recrutador(criar_recrutador())
    _pg_restore_simulado(monkeypatch)
    _importar(client, headers, nome="copia.dump")

    _pg_restore_simulado(monkeypatch, saida="", codigo=1)
    resposta = _importar(client, headers, nome="falso.dump")

    assert resposta.status_code == 400


def test_backup_novo_nunca_sobrescreve_um_existente_do_mesmo_segundo(monkeypatch, tmp_path):
    """Regressão: o backup de segurança feito antes de restaurar saía com o
    mesmo nome de um backup importado no mesmo segundo, e o pg_dump
    sobrescrevia o arquivo que ia ser restaurado."""
    import app.backup as backup
    from datetime import datetime

    class RelogioParado(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 9, 24, 17, 17, 23)

    monkeypatch.setattr(backup, "datetime", RelogioParado)
    (tmp_path / "arq-rsia-20260924-171723.dump").write_bytes(b"importado")
    (tmp_path / "arq-rsia-20260924-171724.dump").write_bytes(b"outro")

    assert backup.caminho_livre(tmp_path).name == "arq-rsia-20260924-171725.dump"
    assert (tmp_path / "arq-rsia-20260924-171723.dump").read_bytes() == b"importado"
