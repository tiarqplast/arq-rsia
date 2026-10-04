"""Importação de currículos recebidos por e-mail (app/email_curriculos.py).

Nenhuma chamada real ao Microsoft Graph nem à IAAP: a caixa é um dicionário
em memória e a IAAP devolve o cadastro definido em cada teste."""
import base64
import json
from datetime import datetime, timedelta

import pytest

import app.email_curriculos as email_curriculos
from app.llm_gateway import ResultadoLLM
from app.models import Alerta, AuditoriaEvento as Auditoria, Candidato, EmailImportacao
from app.routers import candidatos as rotas_candidatos

CADASTRO = {
    "nome": "MARIA DA SILVA", "email": "maria@gmail.com", "cpf": "", "genero": "Feminino", "pais": "Brasil",
    "nascimento": "10/05/1990", "telefone": "(15) 99999-0000", "cep": "", "estado": "SP", "cidade": "Boituva",
    "estado_civil": "Casada", "formacao": "Ensino Superior completo", "ultimo_cargo": "Operadora de Injetora",
    "cargos_aderentes": ["Operador de Injetora"], "pcd": "", "possui_filhos": "", "pretensao_salarial": "",
    "ultima_empresa": "Plasnew", "ultimo_salario": "",
}


def _anexo(nome, conteudo=b"%PDF-1.4 curriculo", inline=False):
    return {"@odata.type": "#microsoft.graph.fileAttachment", "name": nome, "isInline": inline,
            "contentBytes": base64.b64encode(conteudo).decode()}


@pytest.fixture()
def caixa(client, db_session, monkeypatch, tmp_path):
    """Caixa falsa + IAAP falsa. `client` aplica o isolamento de arquivos e
    sessões do conftest (CURRICULOS_DIR, SessionLocal, IA da busca)."""
    from sqlalchemy.orm import sessionmaker

    estado = {"mensagens": {}, "pastas": {"Currículos": "pasta-entrada"}, "movidas": {},
              "cadastro": dict(CADASTRO), "ia_falha": False, "chamadas_ia": []}
    monkeypatch.setattr(email_curriculos, "SessionLocal", sessionmaker(bind=db_session.bind, autoflush=False))
    monkeypatch.setattr(email_curriculos, "ARQUIVO_TRAVA", str(tmp_path / "trava.lock"))
    monkeypatch.setattr(email_curriculos, "_texto_do_anexo", lambda conteudo, ext: "texto do currículo")

    def localizar(caixa_, caminho):
        return estado["pastas"].get(caminho)

    def pasta_filha(caixa_, pai, nome, criar=False):
        return f"{pai}/{nome}"

    def listar(caixa_, pasta_id):
        return [m for m in estado["mensagens"].values() if m["_pasta"] == pasta_id]

    def anexos(caixa_, mensagem_id):
        return [a for a in estado["mensagens"][mensagem_id]["_anexos"]
                if not a.get("isInline")]

    def mover(caixa_, mensagem_id, pasta_id):
        estado["mensagens"][mensagem_id]["_pasta"] = pasta_id
        estado["movidas"][mensagem_id] = pasta_id.rsplit("/", 1)[-1]

    def ia(prompt, **kwargs):
        estado["chamadas_ia"].append(kwargs.get("tarefa"))
        if estado["ia_falha"]:
            raise RuntimeError("IAAP fora do ar")
        texto = "[]" if kwargs.get("tarefa") == "candidatos.sugestoes-vagas.v1" else json.dumps(estado["cadastro"])
        if kwargs.get("validar"):
            kwargs["validar"](texto)
        return ResultadoLLM(texto=texto, modo_solicitado="automatico", provedor_usado="local",
                            modelo_usado="teste", fallback_utilizado=False, duracao_ms=1)

    for nome, funcao in {"graph_localizar_pasta": localizar, "graph_pasta_filha": pasta_filha,
                         "graph_listar_mensagens": listar, "graph_listar_anexos": anexos,
                         "graph_mover_mensagem": mover, "gerar_texto_llm": ia}.items():
        monkeypatch.setattr(email_curriculos, nome, funcao)

    def receber(mensagem_id, anexos_, remetente="maria@gmail.com", assunto="Currículo"):
        estado["mensagens"][mensagem_id] = {
            "id": mensagem_id, "internetMessageId": f"<{mensagem_id}@mail>", "subject": assunto,
            "from": {"emailAddress": {"address": remetente}}, "receivedDateTime": "2026-10-01T12:00:00Z",
            "_pasta": "pasta-entrada", "_anexos": anexos_,
        }

    estado["receber"] = receber
    email_curriculos.salvar_config(
        db_session, {"habilitado": True, "caixa": "selecao@arqplast.com.br", "pasta": "Currículos", "intervalo_min": 15},
        "teste")
    db_session.commit()
    return estado


def test_curriculo_novo_entra_no_banco_marcado_para_revisao(caixa, db_session, criar_vaga):
    criar_vaga(status="publicada")
    caixa["receber"]("m1", [_anexo("curriculo.pdf"), _anexo("logo.png")])

    resultado = email_curriculos.processar_caixa(forcar=True)

    assert resultado["processados"] == 1 and resultado["com_erro"] == 0
    db_session.expire_all()
    candidato = db_session.query(Candidato).one()
    assert (candidato.nome, candidato.email, candidato.origem, candidato.revisao_pendente) == (
        "Maria da Silva", "maria@gmail.com", "email", True)
    assert candidato.estado_civil == "Casado(a)"  # mesma normalização da importação manual
    assert candidato.curriculo_nome_original == "curriculo.pdf"
    assert caixa["movidas"]["m1"] == "Processados"
    registro = db_session.query(EmailImportacao).one()
    assert (registro.status, registro.candidato_id, registro.remetente) == ("importado", candidato.id, "maria@gmail.com")
    # Mesmo fluxo da importação manual: índice da busca e sugestões de vagas.
    assert "candidatos.sugestoes-vagas.v1" in caixa["chamadas_ia"]
    auditoria = db_session.query(Auditoria).filter(Auditoria.acao == "importou currículo").one()
    assert auditoria.responsavel == "IAAP (e-mail)"


def test_candidato_existente_so_tem_o_curriculo_substituido(caixa, db_session, criar_candidato):
    existente = criar_candidato(nome="Maria Revisada", email="MARIA@gmail.com", cidade="Sorocaba",
                                curriculo_arquivo="antigo.pdf", curriculo_nome_original="antigo.pdf")
    caixa["receber"]("m1", [_anexo("novo.pdf")])

    email_curriculos.processar_caixa(forcar=True)

    db_session.expire_all()
    candidato = db_session.get(Candidato, existente.id)
    assert db_session.query(Candidato).count() == 1
    assert (candidato.nome, candidato.cidade, candidato.curriculo_nome_original) == ("Maria Revisada", "Sorocaba", "novo.pdf")
    assert candidato.curriculo_arquivo != "antigo.pdf"
    assert db_session.query(EmailImportacao).one().status == "atualizado"
    assert db_session.query(Auditoria).filter(Auditoria.acao == "atualizou currículo por e-mail").count() == 1
    assert caixa["movidas"]["m1"] == "Processados"


@pytest.mark.parametrize("anexos, motivo", [
    ([], "Nenhum currículo PDF, DOC ou DOCX anexado."),
    ([_anexo("foto.jpg")], "Nenhum currículo PDF, DOC ou DOCX anexado."),
    ([_anexo("grande.pdf", b"x" * (5 * 1024 * 1024 + 1))], "O currículo tem mais de 5 MB."),
])
def test_mensagem_sem_curriculo_valido_vai_para_com_erro(caixa, db_session, anexos, motivo):
    caixa["receber"]("m1", anexos)

    resultado = email_curriculos.processar_caixa(forcar=True)

    assert resultado["com_erro"] == 1
    assert caixa["movidas"]["m1"] == "Com erro"
    assert db_session.query(EmailImportacao).one().erro == motivo
    assert db_session.query(Candidato).count() == 0
    # O RH é avisado no sino do cabeçalho.
    alerta = db_session.query(Alerta).one()
    assert alerta.tipo == "email_curriculo_erro" and alerta.status == "pendente"
    assert motivo in alerta.dados and "Com erro" in alerta.mensagem


def test_encaminhado_pelo_rh_sem_email_no_curriculo_nao_usa_o_email_do_recrutador(caixa, db_session):
    caixa["cadastro"]["email"] = ""
    caixa["receber"]("m1", [_anexo("cv.pdf")], remetente="rh@arqplast.com.br")

    email_curriculos.processar_caixa(forcar=True)

    assert db_session.query(Candidato).count() == 0
    assert "endereço interno" in db_session.query(EmailImportacao).one().erro
    assert caixa["movidas"]["m1"] == "Com erro"


def test_sem_email_no_curriculo_usa_o_remetente_externo(caixa, db_session):
    caixa["cadastro"]["email"] = ""
    caixa["receber"]("m1", [_anexo("cv.pdf")], remetente="Joao.Souza@Hotmail.com")

    email_curriculos.processar_caixa(forcar=True)

    assert db_session.query(Candidato).one().email == "joao.souza@hotmail.com"


def test_falha_da_iaap_mantem_a_mensagem_e_desiste_na_terceira_tentativa(caixa, db_session):
    caixa["ia_falha"] = True
    caixa["receber"]("m1", [_anexo("cv.pdf")])

    for tentativa in (1, 2):
        resultado = email_curriculos.processar_caixa(forcar=True)
        assert resultado["pendentes"] == 1
        assert "m1" not in caixa["movidas"]
        db_session.expire_all()
        registro = db_session.query(EmailImportacao).one()
        assert (registro.status, registro.tentativas) == ("pendente", tentativa)

    email_curriculos.processar_caixa(forcar=True)

    db_session.expire_all()
    registro = db_session.query(EmailImportacao).one()
    assert registro.status == "erro" and "3 tentativas" in registro.erro
    assert caixa["movidas"]["m1"] == "Com erro"
    # Só a desistência gera alerta — as tentativas pendentes, não.
    assert db_session.query(Alerta).count() == 1


def test_iaap_volta_e_a_mensagem_pendente_e_importada(caixa, db_session):
    caixa["ia_falha"] = True
    caixa["receber"]("m1", [_anexo("cv.pdf")])
    email_curriculos.processar_caixa(forcar=True)
    caixa["ia_falha"] = False

    email_curriculos.processar_caixa(forcar=True)

    db_session.expire_all()
    assert db_session.query(EmailImportacao).one().status == "importado"
    assert caixa["movidas"]["m1"] == "Processados"


def test_mensagem_ja_processada_nao_duplica_candidato(caixa, db_session):
    caixa["receber"]("m1", [_anexo("cv.pdf")])
    email_curriculos.processar_caixa(forcar=True)
    # A mensagem volta para a pasta de entrada (ex.: movida de volta à mão).
    caixa["mensagens"]["m1"]["_pasta"] = "pasta-entrada"

    email_curriculos.processar_caixa(forcar=True)

    assert db_session.query(Candidato).count() == 1
    assert db_session.query(EmailImportacao).count() == 1


def test_respeita_o_intervalo_configurado(caixa, db_session):
    caixa["receber"]("m1", [_anexo("cv.pdf")])
    email_curriculos._gravar(db_session, email_curriculos.CHAVE_ULTIMA_EXECUCAO,
                             (datetime.utcnow() - timedelta(minutes=5)).isoformat(), "teste")
    db_session.commit()

    assert email_curriculos.processar_caixa()["executado"] is False
    assert db_session.query(Candidato).count() == 0

    email_curriculos._gravar(db_session, email_curriculos.CHAVE_ULTIMA_EXECUCAO,
                             (datetime.utcnow() - timedelta(minutes=15)).isoformat(), "teste")
    db_session.commit()
    assert email_curriculos.processar_caixa()["executado"] is True


def test_desabilitado_nao_le_a_caixa(caixa, db_session):
    email_curriculos.salvar_config(db_session, {**email_curriculos.obter_config(db_session), "habilitado": False}, "t")
    db_session.commit()
    caixa["receber"]("m1", [_anexo("cv.pdf")])

    assert email_curriculos.processar_caixa(forcar=True)["executado"] is False
    assert "m1" not in caixa["movidas"]


def test_trava_impede_duas_rodadas_simultaneas(caixa):
    with email_curriculos._trava() as obtida:
        assert obtida is True
        assert email_curriculos.processar_caixa(forcar=True)["motivo"] == "Já existe uma leitura da caixa em andamento."


def test_pasta_inexistente_registra_erro_da_rodada(caixa):
    caixa["pastas"].clear()

    resultado = email_curriculos.processar_caixa(forcar=True)

    assert "não foi encontrada" in resultado["erro"]


# ---- Rotas ----

def test_configuracao_so_para_admin(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("recrutador_comum", banco_talentos="editar")
    comum = token_recrutador(criar_recrutador(email="comum@teste.com", perfil="recrutador_comum"))

    assert client.get("/api/sistema/email-curriculos", headers=comum).status_code == 403
    assert client.put("/api/sistema/email-curriculos", json={"habilitado": False}, headers=comum).status_code == 403


def test_admin_salva_configuracao_validada(client, criar_recrutador, token_recrutador):
    admin = token_recrutador(criar_recrutador())

    invalida = client.put("/api/sistema/email-curriculos", headers=admin,
                          json={"habilitado": True, "caixa": "selecao@gmail.com", "pasta": "Currículos", "intervalo_min": 15})
    sem_pasta = client.put("/api/sistema/email-curriculos", headers=admin,
                           json={"habilitado": True, "caixa": "selecao@arqplast.com.br", "pasta": "", "intervalo_min": 15})
    valida = client.put("/api/sistema/email-curriculos", headers=admin,
                        json={"habilitado": True, "caixa": "Selecao@Arqplast.com.br", "pasta": "Currículos", "intervalo_min": 30})

    assert invalida.status_code == 400 and sem_pasta.status_code == 400
    assert valida.status_code == 200
    assert (valida.json()["caixa"], valida.json()["intervalo_min"]) == ("selecao@arqplast.com.br", 30)


def test_historico_lista_importacoes_com_nome_do_candidato(caixa, client, criar_recrutador, token_recrutador):
    caixa["receber"]("m1", [_anexo("cv.pdf")])
    email_curriculos.processar_caixa(forcar=True)

    historico = client.get("/api/sistema/email-curriculos/historico", headers=token_recrutador(criar_recrutador())).json()

    assert [(h["status"], h["candidato_nome"]) for h in historico] == [("importado", "Maria da Silva")]


def test_editar_ou_marcar_revisado_limpa_a_revisao_pendente(client, criar_candidato, criar_recrutador, token_recrutador, db_session):
    admin = token_recrutador(criar_recrutador())
    primeiro = criar_candidato(origem="email", revisao_pendente=True)
    segundo = criar_candidato(origem="email", revisao_pendente=True)

    dados = client.get(f"/api/candidatos/{primeiro.id}", headers=admin).json()
    assert dados["revisao_pendente"] is True and dados["origem"] == "email"
    assert client.put(f"/api/candidatos/{primeiro.id}", json=dados, headers=admin).json()["revisao_pendente"] is False
    assert client.post(f"/api/candidatos/{segundo.id}/marcar-revisado", headers=admin).json()["revisao_pendente"] is False

    assert db_session.query(Auditoria).filter(Auditoria.acao == "revisou cadastro").count() == 2


def test_importacao_manual_continua_igual(client, criar_recrutador, token_recrutador, db_session):
    resposta = client.post(
        "/api/candidatos/importar-curriculo",
        data={"nome": "ana souza", "email": "Ana@Teste.com", "origem_autorizada": "true", "estado_civil": "Casado(a)"},
        files={"curriculo": ("cv.pdf", b"%PDF-1.4 fake", "application/pdf")},
        headers=token_recrutador(criar_recrutador()),
    )

    assert resposta.status_code == 201
    candidato = db_session.query(Candidato).one()
    assert (candidato.nome, candidato.email, candidato.origem, candidato.revisao_pendente) == (
        "Ana Souza", "ana@teste.com", "importacao", False)


@pytest.mark.parametrize("caminho, esperado", [
    ("CURRICULO", "id-curriculo-na-inbox"),           # criada dentro da Caixa de Entrada
    ("Caixa de Entrada/CURRICULO", "id-curriculo-na-inbox"),
    ("Arquivo", "id-arquivo-na-raiz"),                # criada na raiz da caixa
    ("Inexistente", None),
])
def test_localiza_pasta_na_raiz_ou_na_caixa_de_entrada(monkeypatch, caminho, esperado):
    pastas = {("msgfolderroot", "Arquivo"): "id-arquivo-na-raiz", ("inbox", "CURRICULO"): "id-curriculo-na-inbox"}
    monkeypatch.setattr(email_curriculos, "graph_pasta_filha",
                        lambda caixa, pai, nome, criar=False: pastas.get((pai, nome)))

    assert email_curriculos.graph_localizar_pasta("ti2@arqplast.com.br", caminho) == esperado
