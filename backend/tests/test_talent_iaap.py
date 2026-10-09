"""Talent IAAP — critérios e aderência dos perfis externos, reconhecimento
de quem já está no Banco de Talentos e o endpoint /api/talent-iaap/buscar
(IAAP interpretando a frase, critérios revisados sem IA, fontes, erros do
treg e auditoria com custo). Nem a IAAP nem o treg são chamados de verdade."""
import json
from datetime import date, datetime, timedelta

import pytest

from app import config, talent_fontes, talent_iaap, treg_client
from app.llm_gateway import ResultadoLLM
from app.models import AuditoriaEvento, Candidato, CandidatoExperiencia, TalentBusca

HOJE = date(2026, 10, 1)


def _perfil(**dados) -> dict:
    perfil = {
        "fonte": "exa", "id_externo": "x", "nome": "Maria Teste", "cargo_atual": None, "empresa_atual": None,
        "localizacao": None, "linkedin_url": None, "foto_url": None, "resumo": None, "setor_empresa": None,
        "experiencias": [], "formacao": [],
    }
    perfil.update(dados)
    return perfil


GERENTE_PLASTICOS = _perfil(
    cargo_atual="Gerente de Produção", empresa_atual="rose plastic Brasil Embalagens Plasticas",
    localizacao="Sorocaba, São Paulo, Brazil", linkedin_url="https://br.linkedin.com/in/maria-teste",
    experiencias=[
        {"cargo": "Gerente de Produção", "empresa": "rose plastic Brasil Embalagens Plasticas",
         "local": "Sorocaba, São Paulo, Brazil", "inicio": "2021-01", "fim": None},
        {"cargo": "Supervisor de Produção", "empresa": "rose plastic Brasil Embalagens Plasticas",
         "local": "Sorocaba, São Paulo, Brazil", "inicio": "2017-11", "fim": "2021-01"},
    ],
    formacao=[{"curso": "Engenharia Mecânica", "instituicao": "Facens", "inicio": "2011", "fim": "2016"}],
)


def _filtros(**dados) -> dict:
    return talent_iaap.normalizar_filtros(dados)


def _status(avaliacao: dict) -> dict:
    return {c["criterio"]: c["status"] for c in avaliacao["criterios"]}


def test_normalizar_filtros_limpa_repetidos_uf_e_anos():
    filtros = _filtros(cargos=["Gerente de Produção", "gerente de producao", " "], estados=["sp"],
                       anos_experiencia_min="3", descricao_busca="  Gerente   em Sorocaba ")
    assert filtros["cargos"] == ["Gerente de Produção"]
    assert filtros["estados"] == ["SP"]
    assert filtros["anos_experiencia_min"] == 3
    assert filtros["descricao_busca"] == "Gerente em Sorocaba"
    assert _filtros(anos_experiencia_min="muitos")["anos_experiencia_min"] is None
    assert talent_iaap.filtros_vazios(_filtros())
    with pytest.raises(ValueError):
        talent_iaap.normalizar_filtros(["não é objeto"])


def test_descricao_montada_dos_criterios_quando_a_iaap_nao_deu_frase():
    filtros = _filtros(cargos=["Gerente de Produção"], setores=["plástico"], cidades=["Sorocaba"], estados=["SP"],
                       anos_experiencia_min=5)
    assert talent_iaap.descricao_para_busca(filtros) == (
        "Gerente de Produção no setor de plástico com 5+ anos de experiência em Sorocaba, São Paulo, Brasil"
    )
    assert talent_iaap.descricao_para_busca(_filtros(descricao_busca="Frase pronta")) == "Frase pronta"


def test_perfil_que_atende_tudo_tem_nota_maxima():
    filtros = _filtros(cargos=["Gerente de Produção"], cidades=["Sorocaba"], estados=["SP"], setores=["plástico"],
                       formacao=["Engenharia Mecânica"], anos_experiencia_min=5)
    avaliacao = talent_iaap.avaliar_perfil(GERENTE_PLASTICOS, filtros, HOJE)
    assert _status(avaliacao) == {"cargos": "atende", "cidades": "atende", "estados": "atende",
                                  "setores": "atende", "formacao": "atende", "anos_experiencia_min": "atende"}
    assert avaliacao["pontuacao"] == 100 and avaliacao["classificacao"] == "alta"


def test_anos_no_cargo_somam_so_as_experiencias_do_cargo_procurado():
    filtros = _filtros(cargos=["Gerente de Produção"], anos_experiencia_min=5)
    # Gerente desde 2021-01: 5,75 anos; o período de Supervisor não conta.
    [anos] = talent_iaap.avaliar_perfil(GERENTE_PLASTICOS, filtros, HOJE)["criterios"][1:]
    assert anos["trecho"] == "5.8 anos no cargo" and anos["status"] == "atende"
    assert talent_iaap.avaliar_perfil(GERENTE_PLASTICOS, _filtros(cargos=["Gerente de Produção"], anos_experiencia_min=10),
                                      HOJE)["criterios"][1]["status"] == "parcial"
    # Sem cargo procurado, vale a carreira toda (2017-11 a 2026-10).
    sem_cargo = talent_iaap.avaliar_perfil(GERENTE_PLASTICOS, _filtros(anos_experiencia_min=8), HOJE)
    assert sem_cargo["criterios"][0]["trecho"] == "8.9 anos de experiência"
    assert sem_cargo["criterios"][0]["status"] == "atende"


def test_cargo_anterior_e_cidade_de_experiencia_contam_como_parcial():
    perfil = _perfil(
        cargo_atual="Diretor Industrial", localizacao="Campinas, São Paulo, Brazil",
        experiencias=[
            {"cargo": "Diretor Industrial", "empresa": "X", "local": "Campinas", "inicio": "2023-01", "fim": None},
            {"cargo": "Gerente de Produção", "empresa": "Y", "local": "Sorocaba, SP", "inicio": "2018-01", "fim": "2022-12"},
        ],
    )
    avaliacao = talent_iaap.avaliar_perfil(perfil, _filtros(cargos=["Gerente de Produção"], cidades=["Sorocaba"]), HOJE)
    assert _status(avaliacao) == {"cargos": "parcial", "cidades": "parcial"}
    assert avaliacao["pontuacao"] == 50
    assert avaliacao["criterios"][0]["trecho"] == "Já atuou: Gerente de Produção — Y — 2018-01 a 2022-12"


def test_perfil_fora_do_cargo_e_da_regiao_tem_nota_baixa():
    perfil = _perfil(cargo_atual="Consultor Comercial", localizacao="Recife, Pernambuco, Brazil",
                     empresa_atual="Software SA")
    avaliacao = talent_iaap.avaliar_perfil(perfil, _filtros(cargos=["Gerente de Produção"], cidades=["Sorocaba"],
                                                            setores=["plástico"]), HOJE)
    assert set(_status(avaliacao).values()) == {"nao_atende"}
    assert avaliacao["pontuacao"] == 0 and avaliacao["classificacao"] == "baixa"


def test_sem_dado_vale_um_quarto_e_competencia_ausente_nao_reprova():
    perfil = _perfil(cargo_atual="Gerente de Produção")
    avaliacao = talent_iaap.avaliar_perfil(perfil, _filtros(cargos=["Gerente de Produção"], cidades=["Sorocaba"],
                                                            competencias=["Lean"], formacao=["Engenharia"]), HOJE)
    assert _status(avaliacao) == {"cargos": "atende", "cidades": "sem_dado", "competencias": "sem_dado",
                                  "formacao": "sem_dado"}
    assert avaliacao["pontuacao"] == round(100 * (35 + 0.25 * 25) / 60)


def test_empresas_casam_com_qualquer_experiencia():
    avaliacao = talent_iaap.avaliar_perfil(GERENTE_PLASTICOS, _filtros(empresas=["Rose Plastic"]), HOJE)
    assert _status(avaliacao) == {"empresas": "atende"}


@pytest.mark.parametrize("procurada, texto, esperado", [
    ("plastico", "rose plastic brasil embalagens plasticas", True),
    ("embalagem", "hiperplast embalagens", True),
    ("injecao plastica", "gerente de producao injecao plastica pcp", True),
    ("extrusao", "metalurgica exemplo", False),
    ("polimeros", "polimet industria metalurgica", False),
    ("polimeros", "polimeros do brasil", True),
    ("plasticos", "rose plastic", True),
    ("pcp", "planejamento pcp", True),
    ("pcp", "pcpx", False),
])
def test_menciona_aceita_variacao_de_final(procurada, texto, esperado):
    assert talent_iaap.menciona(procurada, texto) is esperado


def test_ordenar_por_nota_e_nome():
    resultados = [{"perfil": {"nome": "B"}, "pontuacao": 50}, {"perfil": {"nome": "A"}, "pontuacao": 50},
                  {"perfil": {"nome": "C"}, "pontuacao": 90}]
    assert [r["perfil"]["nome"] for r in talent_iaap.ordenar(resultados)] == ["C", "A", "B"]


def test_localizar_no_banco_por_nome_cidade_e_empresa(db_session, criar_candidato):
    provavel = criar_candidato(nome="MARIA TESTE", cidade="Sorocaba")
    criar_candidato(nome="João Exemplo", cidade="Recife")
    encontrados = talent_iaap.localizar_no_banco(db_session, [
        GERENTE_PLASTICOS,
        _perfil(nome="Joao Exemplo", localizacao="Votorantim, São Paulo, Brasil"),
        _perfil(nome="Pessoa Nova"),
    ])
    assert encontrados[0] == {"candidato_id": provavel.id, "nome": "MARIA TESTE", "confianca": "provavel"}
    assert encontrados[1]["confianca"] == "possivel"
    assert encontrados[2] is None


# ---- Endpoint ----

@pytest.fixture()
def fontes_fake(monkeypatch):
    monkeypatch.setattr(config, "TREG_TOKEN", "token-teste")
    estado = {"exa": [], "icypeas": [], "erro": {}, "ia": []}

    def exa(descricao, quantidade=10):
        estado["exa"].append((descricao, quantidade))
        if "exa" in estado["erro"]:
            raise estado["erro"]["exa"]
        return talent_fontes.ResultadoBusca(perfis=[GERENTE_PLASTICOS], custo_micro=7000, call_ids=["c1"])

    def icypeas(cargos, locais=None, quantidade=10, pagina=None):
        estado["icypeas"].append((cargos, locais, quantidade, pagina))
        if "icypeas" in estado["erro"]:
            raise estado["erro"]["icypeas"]
        duplicada = dict(GERENTE_PLASTICOS, fonte="icypeas", linkedin_url="https://www.linkedin.com/in/Maria-Teste")
        outra = _perfil(fonte="icypeas", nome="Pessoa Icypeas", cargo_atual="Gerente Industrial",
                        localizacao="Sorocaba, São Paulo, Brasil")
        return talent_fontes.ResultadoBusca(perfis=[duplicada, outra], custo_micro=760, total_estimado=263,
                                            proxima_pagina="pag-2")

    def ia(prompt, **kwargs):
        estado["ia"].append(prompt)
        criterios = {"cargos": ["Gerente de Produção", "Gerente Industrial"], "cidades": ["Sorocaba", "Votorantim"],
                     "estados": ["SP"], "setores": ["plástico"],
                     "descricao_busca": "Gerente de Produção em indústria de plásticos na região de Sorocaba, SP, Brasil"}
        return ResultadoLLM(texto=json.dumps(criterios), modo_solicitado="automatico", provedor_usado="local",
                            modelo_usado="teste", fallback_utilizado=False, duracao_ms=1)

    monkeypatch.setattr(talent_fontes, "buscar_exa", exa)
    monkeypatch.setattr(talent_fontes, "buscar_icypeas", icypeas)
    monkeypatch.setattr(talent_iaap, "gerar_texto_llm", ia)
    return estado


def test_busca_interpreta_frase_pontua_e_audita(client, db_session, criar_recrutador, token_recrutador, fontes_fake):
    resposta = client.post("/api/talent-iaap/buscar",
                           json={"consulta": "Gerente de Produção, região de Sorocaba, indústria de plásticos"},
                           headers=token_recrutador(criar_recrutador(nome="Ana RH")))

    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert "região de Sorocaba" in fontes_fake["ia"][0]
    assert fontes_fake["exa"] == [("Gerente de Produção em indústria de plásticos na região de Sorocaba, SP, Brasil", 10)]
    assert fontes_fake["icypeas"] == []
    assert dados["fontes_usadas"] == ["exa"]
    assert dados["custo_usd"] == pytest.approx(0.007)
    [resultado] = dados["resultados"]
    assert resultado["perfil"]["nome"] == "Maria Teste"
    assert resultado["pontuacao"] == 100 and resultado["classificacao"] == "alta"
    assert resultado["no_banco"] is None
    evento = db_session.query(AuditoriaEvento).filter_by(entidade="talent_iaap").one()
    assert evento.responsavel == "Ana RH"
    assert "US$ 0.0070" in evento.descricao and "1 perfil(is)" in evento.descricao


def test_buscar_mais_com_criterios_revisados_nao_chama_ia(client, criar_recrutador, token_recrutador, fontes_fake):
    resposta = client.post("/api/talent-iaap/buscar", json={
        "filtros": {"cargos": ["Gerente de Produção"], "cidades": ["Sorocaba"]},
        "fontes": ["exa", "icypeas"], "quantidade": 5,
    }, headers=token_recrutador(criar_recrutador()))

    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert fontes_fake["ia"] == []
    assert fontes_fake["icypeas"] == [(["Gerente de Produção"], ["Sorocaba"], 5, None)]
    assert dados["descricao_usada"] == "Gerente de Produção em Sorocaba, Brasil"
    # A mesma pessoa vinda das duas fontes aparece uma vez só (a da Exa).
    assert [(r["perfil"]["fonte"], r["perfil"]["nome"]) for r in dados["resultados"]] == [
        ("exa", "Maria Teste"), ("icypeas", "Pessoa Icypeas")]
    assert dados["custo_usd"] == pytest.approx(0.00776)
    assert dados["total_estimado_icypeas"] == 263 and dados["mais_icypeas"] is True
    assert "pagina_icypeas" not in dados  # o token fica só no servidor


def test_falha_de_uma_fonte_vira_aviso(client, criar_recrutador, token_recrutador, fontes_fake):
    fontes_fake["erro"]["icypeas"] = treg_client.TregError("Provedor sobrecarregado.", 503)
    resposta = client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente"]}, "fontes": ["exa", "icypeas"]},
                           headers=token_recrutador(criar_recrutador()))
    assert resposta.status_code == 200
    assert resposta.json()["fontes_usadas"] == ["exa"]
    assert resposta.json()["avisos"] == ["icypeas: Provedor sobrecarregado."]


@pytest.mark.parametrize("status_treg, status_api", [(402, 402), (503, 503), (500, 502), (None, 502)])
def test_falha_de_todas_as_fontes_devolve_o_erro_do_treg(client, criar_recrutador, token_recrutador, fontes_fake,
                                                          status_treg, status_api):
    fontes_fake["erro"]["exa"] = treg_client.TregError("Saldo do treg insuficiente.", status_treg)
    resposta = client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente"]}},
                           headers=token_recrutador(criar_recrutador()))
    assert resposta.status_code == status_api
    assert resposta.json()["detail"] == "Saldo do treg insuficiente."


def test_icypeas_sem_cargo_avisa_e_nao_chama(client, criar_recrutador, token_recrutador, fontes_fake):
    resposta = client.post("/api/talent-iaap/buscar", json={"filtros": {"cidades": ["Sorocaba"]}, "fontes": ["icypeas"]},
                           headers=token_recrutador(criar_recrutador()))
    assert resposta.status_code == 422
    assert "precisa de ao menos um cargo" in resposta.json()["detail"]
    assert fontes_fake["icypeas"] == []


def test_validacoes_de_entrada(client, criar_recrutador, token_recrutador, fontes_fake, monkeypatch):
    headers = token_recrutador(criar_recrutador())
    assert client.post("/api/talent-iaap/buscar", json={}, headers=headers).status_code == 422
    assert client.post("/api/talent-iaap/buscar", json={"filtros": {}}, headers=headers).status_code == 422
    assert client.post("/api/talent-iaap/buscar", json={"consulta": "x", "fontes": ["google"]},
                       headers=headers).status_code == 422
    monkeypatch.setattr(config, "TREG_TOKEN", "")
    resposta = client.post("/api/talent-iaap/buscar", json={"consulta": "x"}, headers=headers)
    assert resposta.status_code == 503
    assert fontes_fake["exa"] == [] and fontes_fake["ia"] == []


def test_status_e_permissao(client, criar_recrutador, token_recrutador, fontes_fake):
    resposta = client.get("/api/talent-iaap/status", headers=token_recrutador(criar_recrutador()))
    assert resposta.json()["configurado"] is True
    assert resposta.json()["custo_maximo_usd"] == config.TREG_CUSTO_MAXIMO_USD
    sem_acesso = token_recrutador(criar_recrutador(email="sem@teste.com", perfil="sem_perfil"))
    assert client.post("/api/talent-iaap/buscar", json={"consulta": "x"}, headers=sem_acesso).status_code == 403
    assert client.get("/api/talent-iaap/status").status_code in (401, 403)


# ---- Histórico (talent_buscas) ----

def test_busca_fica_no_historico_e_reabre_sem_custo(client, db_session, criar_recrutador, token_recrutador, fontes_fake):
    headers = token_recrutador(criar_recrutador(nome="Ana RH"))
    dados = client.post("/api/talent-iaap/buscar", json={"consulta": "Gerente de Produção em Sorocaba"},
                        headers=headers).json()

    busca = db_session.get(TalentBusca, dados["busca_id"])
    assert busca.recrutador_nome == "Ana RH" and busca.consulta == "Gerente de Produção em Sorocaba"
    assert busca.custo_micro == 7000 and busca.chamadas == 1 and busca.total_perfis == 1 and busca.fontes == "exa"

    [resumo] = client.get("/api/talent-iaap/buscas", headers=headers).json()
    assert resumo["id"] == busca.id and resumo["custo_usd"] == pytest.approx(0.007) and resumo["expurgada"] is False

    reaberta = client.get(f"/api/talent-iaap/buscas/{busca.id}", headers=headers).json()
    assert reaberta["custo_usd"] == 0 and reaberta["custo_total_usd"] == pytest.approx(0.007)
    assert [r["perfil"]["nome"] for r in reaberta["resultados"]] == ["Maria Teste"]
    assert len(fontes_fake["exa"]) == 1
    assert client.get("/api/talent-iaap/buscas/999", headers=headers).status_code == 404


def test_buscar_mais_junta_perfis_e_soma_custo_na_mesma_busca(client, db_session, criar_recrutador, token_recrutador,
                                                              fontes_fake):
    headers = token_recrutador(criar_recrutador())
    primeira = client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente de Produção"]}},
                           headers=headers).json()
    mais = client.post("/api/talent-iaap/buscar", json={
        "busca_id": primeira["busca_id"], "filtros": {"cargos": ["Gerente de Produção"]}, "fontes": ["icypeas"],
    }, headers=headers).json()

    assert mais["busca_id"] == primeira["busca_id"]
    assert mais["fontes_usadas"] == ["icypeas"]
    assert [r["perfil"]["nome"] for r in mais["resultados"]] == ["Maria Teste", "Pessoa Icypeas"]
    assert mais["custo_usd"] == pytest.approx(0.00076) and mais["custo_total_usd"] == pytest.approx(0.00776)
    assert mais["mais_icypeas"] is True
    # O segundo "buscar mais" segue da página guardada; mudar os cargos recomeça.
    client.post("/api/talent-iaap/buscar", json={"busca_id": primeira["busca_id"], "filtros": {"cargos": ["Gerente de Produção"]},
                "fontes": ["icypeas"]}, headers=headers)
    client.post("/api/talent-iaap/buscar", json={"busca_id": primeira["busca_id"], "filtros": {"cargos": ["Gerente Industrial"]},
                "fontes": ["icypeas"]}, headers=headers)
    assert [chamada[3] for chamada in fontes_fake["icypeas"]] == [None, "pag-2", None]
    busca = db_session.get(TalentBusca, primeira["busca_id"])
    db_session.refresh(busca)
    assert busca.fontes == "exa,icypeas" and busca.chamadas == 4 and busca.total_perfis == 2
    assert db_session.query(TalentBusca).count() == 1
    eventos = db_session.query(AuditoriaEvento).filter_by(entidade="talent_iaap").all()
    assert "Continuou a busca externa" in eventos[-1].descricao


def test_expurgo_apaga_perfis_antigos_mas_mantem_custo(client, db_session, criar_recrutador, token_recrutador,
                                                       fontes_fake):
    headers = token_recrutador(criar_recrutador())
    dados = client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente"]}}, headers=headers).json()
    busca = db_session.get(TalentBusca, dados["busca_id"])
    busca.atualizado_em = datetime.utcnow() - timedelta(days=config.TALENT_RETENCAO_DIAS + 1)
    db_session.commit()

    [resumo] = client.get("/api/talent-iaap/buscas", headers=headers).json()
    assert resumo["expurgada"] is True and resumo["custo_usd"] == pytest.approx(0.007)
    reaberta = client.get(f"/api/talent-iaap/buscas/{busca.id}", headers=headers).json()
    assert reaberta["resultados"] == [] and reaberta["expurgada"] is True
    db_session.refresh(busca)
    assert busca.resultados is None and busca.custo_micro == 7000

    continuar = client.post("/api/talent-iaap/buscar", json={"busca_id": busca.id, "filtros": {"cargos": ["Gerente"]}},
                            headers=headers)
    assert continuar.status_code == 409


def test_status_mostra_gasto_do_mes(client, db_session, criar_recrutador, token_recrutador, fontes_fake):
    headers = token_recrutador(criar_recrutador())
    db_session.add(TalentBusca(filtros="{}", descricao_usada="antiga", fontes="exa", custo_micro=99000,
                               criado_em=datetime.utcnow() - timedelta(days=40)))
    db_session.commit()
    client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente"]}}, headers=headers)
    client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Supervisor"]}}, headers=headers)

    status = client.get("/api/talent-iaap/status", headers=headers).json()
    # 40 dias atrás é sempre antes do dia 1º do mês corrente.
    assert status["buscas_mes"] == 2 and status["gasto_mes_usd"] == pytest.approx(0.014)
    assert status["retencao_dias"] == config.TALENT_RETENCAO_DIAS


def test_mesmo_linkedin_confirma_candidato_mesmo_com_outro_nome(db_session, criar_candidato):
    candidato = criar_candidato(nome="Maria T. Silva", linkedin_url="linkedin.com/in/maria-teste")
    [encontrado] = talent_iaap.localizar_no_banco(db_session, [GERENTE_PLASTICOS])
    assert encontrado == {"candidato_id": candidato.id, "nome": "Maria T. Silva", "confianca": "confirmado"}


# ---- Importação para o Banco de Talentos ----

@pytest.mark.parametrize("localizacao, esperado", [
    ("Sorocaba, São Paulo, Brazil", ("Sorocaba", "SP", "Brasil")),
    ("Votorantim, State of São Paulo, Brasil", ("Votorantim", "SP", "Brasil")),
    ("São Paulo, São Paulo, Brazil", ("São Paulo", "SP", "Brasil")),
    ("Itu, SP", ("Itu", "SP", None)),
    ("Brazil", (None, None, "Brasil")),
    (None, (None, None, None)),
])
def test_separar_localizacao(localizacao, esperado):
    assert talent_iaap.separar_localizacao(localizacao) == esperado


def _busca_salva(client, headers):
    return client.post("/api/talent-iaap/buscar", json={"filtros": {"cargos": ["Gerente de Produção"]}},
                       headers=headers).json()


def test_importar_cria_candidato_sem_email_com_experiencias_e_auditoria(client, db_session, criar_recrutador,
                                                                       token_recrutador, fontes_fake):
    headers = token_recrutador(criar_recrutador(nome="Ana RH"))
    busca = _busca_salva(client, headers)

    resposta = client.post(f"/api/talent-iaap/buscas/{busca['busca_id']}/importar", json={
        "fonte": "exa", "id_externo": "x", "confirmacao_lgpd": True,
    }, headers=headers)

    assert resposta.status_code == 201, resposta.text
    candidato = db_session.get(Candidato, resposta.json()["candidato_id"])
    assert candidato.nome == "Maria Teste" and candidato.email is None
    assert (candidato.cidade, candidato.estado, candidato.pais) == ("Sorocaba", "SP", "Brasil")
    assert candidato.ultimo_cargo == "Gerente de Produção"
    assert candidato.ultima_empresa == "rose plastic Brasil Embalagens Plasticas"
    assert candidato.formacao == "Engenharia Mecânica — Facens"
    assert candidato.linkedin_url == "linkedin.com/in/maria-teste"
    assert candidato.origem == "talent_iaap" and candidato.perfil_indexado_em is not None
    assert "rose plastic" in candidato.curriculo_texto
    experiencias = db_session.query(CandidatoExperiencia).filter_by(candidato_id=candidato.id).order_by(CandidatoExperiencia.ordem).all()
    assert [(e.cargo, e.inicio, e.fim, e.cidade) for e in experiencias] == [
        ("Gerente de Produção", "01/2021", "atual", "Sorocaba"),
        ("Supervisor de Produção", "11/2017", "01/2021", "Sorocaba"),
    ]
    evento = db_session.query(AuditoriaEvento).filter_by(acao="importou perfil externo").one()
    assert evento.responsavel == "Ana RH" and "legítimo interesse" in evento.descricao

    # Reaberta, a busca já mostra a pessoa como "confirmado" (mesmo LinkedIn)
    # e uma segunda importação é recusada.
    reaberta = client.get(f"/api/talent-iaap/buscas/{busca['busca_id']}", headers=headers).json()
    assert reaberta["resultados"][0]["no_banco"]["confianca"] == "confirmado"
    de_novo = client.post(f"/api/talent-iaap/buscas/{busca['busca_id']}/importar", json={
        "fonte": "exa", "id_externo": "x", "confirmacao_lgpd": True, "confirmar_homonimo": True,
    }, headers=headers)
    assert de_novo.status_code == 409 and "já está no Banco" in de_novo.json()["detail"]

    # No Banco de Talentos ele aparece como prospectado, sem e-mail, e entra
    # na busca inteligente pelas experiências do perfil.
    [banco] = [c for c in client.get("/api/candidatos", headers=headers).json() if c["id"] == candidato.id]
    assert banco["email"] is None and banco["prospectado"] is True and banco["origem"] == "talent_iaap"
    achados = client.post("/api/candidatos/busca-inteligente", json={"filtros": {"empresas": ["Rose Plastic"]}},
                          headers=headers).json()["resultados"]
    assert [r["candidato"]["id"] for r in achados] == [candidato.id]
    assert achados[0]["evidencias"][0]["forca"] == "forte"


def test_importar_exige_lgpd_perfil_da_busca_e_email_valido(client, criar_recrutador, token_recrutador, fontes_fake,
                                                           criar_candidato):
    headers = token_recrutador(criar_recrutador())
    busca = _busca_salva(client, headers)
    url = f"/api/talent-iaap/buscas/{busca['busca_id']}/importar"

    assert client.post(url, json={"fonte": "exa", "id_externo": "x"}, headers=headers).status_code == 400
    assert client.post(url, json={"fonte": "exa", "id_externo": "outro", "confirmacao_lgpd": True},
                       headers=headers).status_code == 404
    assert client.post("/api/talent-iaap/buscas/999/importar", json={"fonte": "exa", "id_externo": "x",
                       "confirmacao_lgpd": True}, headers=headers).status_code == 404
    assert client.post(url, json={"fonte": "exa", "id_externo": "x", "email": "sem-arroba", "confirmacao_lgpd": True},
                       headers=headers).status_code == 422
    criar_candidato(nome="Outra Pessoa", email="maria@exemplo.com")
    duplicado = client.post(url, json={"fonte": "exa", "id_externo": "x", "email": "Maria@Exemplo.com",
                                       "confirmacao_lgpd": True}, headers=headers)
    assert duplicado.status_code == 409 and "Outra Pessoa" in duplicado.json()["detail"]


def test_homonimo_exige_confirmacao_e_email_informado_e_gravado(client, db_session, criar_recrutador, token_recrutador,
                                                                fontes_fake, criar_candidato):
    headers = token_recrutador(criar_recrutador())
    criar_candidato(nome="Maria Teste", cidade="Recife")
    busca = _busca_salva(client, headers)
    url = f"/api/talent-iaap/buscas/{busca['busca_id']}/importar"

    sem_confirmar = client.post(url, json={"fonte": "exa", "id_externo": "x", "confirmacao_lgpd": True}, headers=headers)
    assert sem_confirmar.status_code == 409 and "Confira se é outra pessoa" in sem_confirmar.json()["detail"]
    resposta = client.post(url, json={"fonte": "exa", "id_externo": "x", "email": " Maria.Nova@Exemplo.com ",
                                      "confirmacao_lgpd": True, "confirmar_homonimo": True}, headers=headers)
    assert resposta.status_code == 201
    assert db_session.get(Candidato, resposta.json()["candidato_id"]).email == "maria.nova@exemplo.com"


def test_importar_exige_editar_talent_iaap_e_banco(client, criar_recrutador, token_recrutador, fontes_fake,
                                                   criar_perfil_acesso):
    busca = _busca_salva(client, token_recrutador(criar_recrutador()))
    url = f"/api/talent-iaap/buscas/{busca['busca_id']}/importar"
    corpo = {"fonte": "exa", "id_externo": "x", "confirmacao_lgpd": True}
    criar_perfil_acesso("so_talent", talent_iaap="editar", banco_talentos="visualizar")
    criar_perfil_acesso("so_banco", talent_iaap="visualizar", banco_talentos="editar")
    criar_perfil_acesso("os_dois", talent_iaap="editar", banco_talentos="editar")
    so_talent = token_recrutador(criar_recrutador(email="a@teste.com", perfil="so_talent"))
    so_banco = token_recrutador(criar_recrutador(email="b@teste.com", perfil="so_banco"))
    os_dois = token_recrutador(criar_recrutador(email="c@teste.com", perfil="os_dois"))
    assert client.post(url, json=corpo, headers=so_talent).status_code == 403
    assert client.post(url, json=corpo, headers=so_banco).status_code == 403
    assert client.post(url, json=corpo, headers=os_dois).status_code == 201


def test_visualizar_talent_iaap_consulta_historico_mas_nao_busca(client, criar_recrutador, token_recrutador,
                                                                 fontes_fake, criar_perfil_acesso):
    busca = _busca_salva(client, token_recrutador(criar_recrutador()))
    criar_perfil_acesso("consulta", talent_iaap="visualizar")
    criar_perfil_acesso("so_banco_talentos", banco_talentos="editar")
    consulta = token_recrutador(criar_recrutador(email="consulta@teste.com", perfil="consulta"))
    so_banco = token_recrutador(criar_recrutador(email="banco@teste.com", perfil="so_banco_talentos"))

    assert client.get("/api/talent-iaap/status", headers=consulta).status_code == 200
    assert len(client.get("/api/talent-iaap/buscas", headers=consulta).json()) == 1
    assert client.get(f"/api/talent-iaap/buscas/{busca['busca_id']}", headers=consulta).status_code == 200
    assert client.post("/api/talent-iaap/buscar", json={"consulta": "x"}, headers=consulta).status_code == 403
    assert len(fontes_fake["exa"]) == 1  # só a busca do admin
    # Banco de Talentos não libera mais a Talent IAAP (a busca é cobrada).
    assert client.get("/api/talent-iaap/status", headers=so_banco).status_code == 403


def test_prospectado_sem_email_pode_ser_editado_e_ganhar_email(client, db_session, criar_recrutador, token_recrutador,
                                                               fontes_fake):
    headers = token_recrutador(criar_recrutador())
    busca = _busca_salva(client, headers)
    candidato_id = client.post(f"/api/talent-iaap/buscas/{busca['busca_id']}/importar", json={
        "fonte": "exa", "id_externo": "x", "confirmacao_lgpd": True}, headers=headers).json()["candidato_id"]

    sem_email = client.put(f"/api/candidatos/{candidato_id}", json={"nome": "Maria Teste", "email": "", "telefone": "15 99999-0000"},
                           headers=headers)
    assert sem_email.status_code == 200, sem_email.text
    candidato = db_session.get(Candidato, candidato_id)
    db_session.refresh(candidato)
    assert candidato.email is None  # vazio de verdade, não "" (o e-mail é único)
    eventos = db_session.query(AuditoriaEvento).filter_by(entidade_id=candidato_id, acao="atualizou cadastro").all()
    assert all("e-mail" not in e.descricao for e in eventos)
    com_email = client.put(f"/api/candidatos/{candidato_id}", json={"nome": "Maria Teste", "email": "maria@exemplo.com"},
                           headers=headers)
    assert com_email.status_code == 200 and com_email.json()["email"] == "maria@exemplo.com"
    # Depois de informado, o e-mail não pode voltar a ficar vazio.
    assert client.put(f"/api/candidatos/{candidato_id}", json={"nome": "Maria Teste", "email": ""},
                      headers=headers).status_code == 400


# ---- Contato sob demanda ----

@pytest.fixture()
def contato_fake(monkeypatch):
    estado = {"email": [], "telefone": []}

    def email(perfil):
        estado["email"].append(perfil["nome"])
        return talent_fontes.ResultadoContato("maria@rose-plastic.com.br", "verificado", custo_micro=4834, call_ids=["c1", "c2"])

    def telefone(perfil, email=None):
        estado["telefone"].append(email)
        return talent_fontes.ResultadoContato("+5515999990000", "encontrado", tipo_linha="mobile", custo_micro=4834, call_ids=["c3"])

    monkeypatch.setattr(talent_fontes, "buscar_email", email)
    monkeypatch.setattr(talent_fontes, "buscar_telefone", telefone)
    return estado


def test_contato_cobra_uma_vez_guarda_no_perfil_e_audita_sem_o_dado(client, db_session, criar_recrutador, token_recrutador,
                                                                     fontes_fake, contato_fake):
    headers = token_recrutador(criar_recrutador(nome="Ana RH"))
    busca = _busca_salva(client, headers)
    url = f"/api/talent-iaap/buscas/{busca['busca_id']}/contato"

    email = client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "email"}, headers=headers)
    assert email.status_code == 200, email.text
    assert email.json()["contato"]["email"] == "maria@rose-plastic.com.br"
    assert email.json()["contato"]["email_status"] == "verificado"
    assert email.json()["custo_usd"] == pytest.approx(0.004834)
    assert email.json()["custo_total_usd"] == pytest.approx(0.007 + 0.004834)

    de_novo = client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "email"}, headers=headers).json()
    assert de_novo["custo_usd"] == 0 and contato_fake["email"] == ["Maria Teste"]

    telefone = client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "telefone"}, headers=headers).json()
    assert telefone["contato"]["telefone"] == "+5515999990000" and telefone["contato"]["email"] == "maria@rose-plastic.com.br"
    assert contato_fake["telefone"] == ["maria@rose-plastic.com.br"]  # o e-mail achado ajuda a achar o telefone

    reaberta = client.get(f"/api/talent-iaap/buscas/{busca['busca_id']}", headers=headers).json()
    assert reaberta["resultados"][0]["perfil"]["contato"]["telefone_tipo"] == "mobile"
    salvo = db_session.get(TalentBusca, busca["busca_id"])
    db_session.refresh(salvo)
    assert salvo.custo_micro == 7000 + 2 * 4834 and salvo.chamadas == 1 + 2 + 1
    eventos = db_session.query(AuditoriaEvento).filter_by(acao="buscou contato de perfil externo").all()
    assert len(eventos) == 2 and all(e.responsavel == "Ana RH" for e in eventos)
    assert all("rose-plastic" not in e.descricao and "99999" not in e.descricao for e in eventos)
    assert "encontrado, custo US$ 0.0048" in eventos[0].descricao

    # Importado depois, o telefone já entra no cadastro.
    candidato_id = client.post(f"/api/talent-iaap/buscas/{busca['busca_id']}/importar", json={
        "fonte": "exa", "id_externo": "x", "email": "maria@rose-plastic.com.br", "confirmacao_lgpd": True,
    }, headers=headers).json()["candidato_id"]
    candidato = db_session.get(Candidato, candidato_id)
    assert (candidato.email, candidato.telefone) == ("maria@rose-plastic.com.br", "+5515999990000")


def test_contato_validacoes_e_permissao(client, db_session, criar_recrutador, token_recrutador, fontes_fake, contato_fake,
                                        criar_perfil_acesso, monkeypatch):
    headers = token_recrutador(criar_recrutador())
    busca = _busca_salva(client, headers)
    url = f"/api/talent-iaap/buscas/{busca['busca_id']}/contato"
    assert client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "fax"}, headers=headers).status_code == 422
    assert client.post(url, json={"fonte": "exa", "id_externo": "nao-existe", "tipo": "email"}, headers=headers).status_code == 404
    assert client.post("/api/talent-iaap/buscas/999/contato", json={"fonte": "exa", "id_externo": "x", "tipo": "email"},
                       headers=headers).status_code == 404
    criar_perfil_acesso("so_consulta", talent_iaap="visualizar")
    consulta = token_recrutador(criar_recrutador(email="c@teste.com", perfil="so_consulta"))
    assert client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "email"}, headers=consulta).status_code == 403

    def sem_linkedin(perfil):
        raise ValueError("Este perfil não tem LinkedIn; sem ele não é possível buscar o contato.")
    monkeypatch.setattr(talent_fontes, "buscar_email", sem_linkedin)
    resposta = client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "email"}, headers=headers)
    assert resposta.status_code == 422 and "LinkedIn" in resposta.json()["detail"]

    def sem_saldo(perfil):
        raise treg_client.TregError("Saldo do treg insuficiente.", 402)
    monkeypatch.setattr(talent_fontes, "buscar_email", sem_saldo)
    assert client.post(url, json={"fonte": "exa", "id_externo": "x", "tipo": "email"}, headers=headers).status_code == 402
    # Falhas não marcam o contato como buscado: dá para tentar de novo.
    salvo = db_session.get(TalentBusca, busca["busca_id"])
    db_session.refresh(salvo)
    assert "email_buscado_em" not in json.dumps(salvo.resultados)
