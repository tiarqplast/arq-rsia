"""Talent IAAP — cliente treg e adaptadores Exa/Icypeas: headers de
autenticação, teto de gasto e idempotência, tradução de erros (402, 401,
503, rede), leitura do custo e normalização dos dois formatos de provedor
para o perfil único. O treg nunca é chamado de verdade — o cliente HTTP é
trocado por um httpx.MockTransport com respostas no formato real."""
import json

import httpx
import pytest

from app import config, talent_fontes, treg_client

RESPOSTA_EXA = {
    "requestId": "r1",
    "results": [
        {
            "id": "https://exa.ai/library/person/abc",
            "title": "Maria Teste",
            "url": "https://br.linkedin.com/in/maria-teste-123/",
            "image": "https://media.licdn.com/foto.jpg",
            "entities": [{"type": "person", "properties": {
                "name": "Maria Teste",
                "location": "Sorocaba, São Paulo, Brazil",
                "workHistory": [
                    {"title": "Gerente de Produção", "location": "Sorocaba, São Paulo, Brazil",
                     "dates": {"from": "2021-01-01", "to": None},
                     "company": {"name": "Plásticos Exemplo Ltda"}},
                    {"title": "Supervisor de Produção", "dates": {"from": "2017-11-01", "to": "2021-01-01"},
                     "company": {"name": "Plásticos Exemplo Ltda"}},
                ],
                "educationHistory": [
                    {"degree": "Engenharia Mecânica", "dates": {"from": "2011", "to": "2016"},
                     "institution": {"name": "Facens"}},
                ],
            }}],
        },
        {"id": "sem-nome", "title": "", "url": "https://exa.ai/x", "entities": []},
    ],
    "costDollars": {"total": 0.007},
}

RESPOSTA_ICYPEAS = {
    "total": 263,
    "success": True,
    "leads": [
        {"firstname": "João", "lastname": "Exemplo", "headline": "Gerente Industrial",
         "profileUrl": "https://www.linkedin.com/in/joao-exemplo", "lastJobTitle": "Gerente Industrial",
         "lastJobStartDate": "01-2019", "address": "Votorantim, São Paulo, Brasil",
         "lastCompanyName": "Metalúrgica Exemplo", "lastCompanyIndustry": "Metalurgia"},
    ],
    "pagination": {"token": "pagina-2", "size": 1},
}


@pytest.fixture()
def treg_fake(monkeypatch):
    monkeypatch.setattr(config, "TREG_TOKEN", "token-teste")
    monkeypatch.setattr(config, "TREG_ORG", "arqplast")
    monkeypatch.setattr(config, "TREG_BASE_URL", "https://treg.teste")
    monkeypatch.setattr(config, "TREG_CUSTO_MAXIMO_USD", 0.10)
    estado = {"requisicoes": [], "status": 200, "corpo": {}, "headers": {}, "excecao": None}

    def responder(requisicao: httpx.Request) -> httpx.Response:
        estado["requisicoes"].append(requisicao)
        if estado["excecao"]:
            raise estado["excecao"]
        corpo = estado["corpo"]
        conteudo = corpo if isinstance(corpo, str) else json.dumps(corpo)
        return httpx.Response(estado["status"], content=conteudo.encode(), headers=estado["headers"])

    monkeypatch.setattr(treg_client, "_cliente_http",
                        lambda: httpx.Client(transport=httpx.MockTransport(responder)))
    return estado


def test_chamar_envia_token_org_teto_e_idempotencia(treg_fake):
    treg_fake["corpo"] = {"ok": True}
    treg_fake["headers"] = {"X-Treg-Cost-Micro": "7000", "X-Treg-Call-Id": "call-1"}

    resposta = treg_client.chamar("exa.people.search", {"query": "x"})

    requisicao = treg_fake["requisicoes"][0]
    assert str(requisicao.url) == "https://treg.teste/call/exa.people.search"
    assert requisicao.headers["X-Treg-Token"] == "token-teste"
    assert requisicao.headers["X-Treg-Org"] == "arqplast"
    assert requisicao.headers["X-Treg-Route-Max-Cost"] == "0.1000"
    assert json.loads(requisicao.content) == {"query": "x"}
    assert resposta.dados == {"ok": True}
    assert resposta.custo_micro == 7000 and resposta.custo_usd == pytest.approx(0.007)
    assert resposta.call_id == "call-1"


def test_mesma_busca_repete_a_chave_de_idempotencia(treg_fake):
    treg_fake["corpo"] = {}
    treg_client.chamar("exa.people.search", {"query": "a", "numResults": 10})
    treg_client.chamar("exa.people.search", {"numResults": 10, "query": "a"})
    treg_client.chamar("exa.people.search", {"query": "b", "numResults": 10})
    chaves = [r.headers["Idempotency-Key"] for r in treg_fake["requisicoes"]]
    assert chaves[0] == chaves[1] != chaves[2]


def test_sem_token_nao_chama_o_treg(treg_fake, monkeypatch):
    monkeypatch.setattr(config, "TREG_TOKEN", "")
    with pytest.raises(treg_client.TregError, match="TREG_TOKEN"):
        treg_client.chamar("exa.people.search", {"query": "x"})
    assert treg_fake["requisicoes"] == []


def test_sem_org_nao_envia_header(treg_fake, monkeypatch):
    monkeypatch.setattr(config, "TREG_ORG", "")
    treg_fake["corpo"] = {}
    treg_client.chamar("exa.people.search", {"query": "x"})
    assert "X-Treg-Org" not in treg_fake["requisicoes"][0].headers


@pytest.mark.parametrize("status, trecho", [
    (402, "Saldo do treg insuficiente"),
    (401, "Token do treg inválido"),
    (503, "sobrecarregado"),
    (500, "erro 500"),
])
def test_erros_http_viram_mensagem_para_o_recrutador(treg_fake, status, trecho):
    treg_fake["status"] = status
    treg_fake["corpo"] = {"error": "x"}
    treg_fake["headers"] = {"Retry-After": "30"}
    with pytest.raises(treg_client.TregError, match=trecho) as erro:
        treg_client.chamar("exa.people.search", {"query": "x"})
    assert erro.value.status == status
    assert erro.value.tentar_em_segundos == 30


def test_falha_de_rede_e_resposta_nao_json(treg_fake):
    treg_fake["excecao"] = httpx.ConnectError("sem rota")
    with pytest.raises(treg_client.TregError, match="Falha ao conectar"):
        treg_client.chamar("exa.people.search", {"query": "x"})
    treg_fake["excecao"] = None
    treg_fake["corpo"] = "<html>erro</html>"
    with pytest.raises(treg_client.TregError, match="Resposta inválida"):
        treg_client.chamar("exa.people.search", {"query": "x"})


def test_buscar_exa_normaliza_historico_e_ignora_resultado_sem_nome(treg_fake):
    treg_fake["corpo"] = RESPOSTA_EXA
    treg_fake["headers"] = {"X-Treg-Cost-Micro": "7000", "X-Treg-Call-Id": "call-exa"}

    resultado = talent_fontes.buscar_exa("Gerente de Produção em Sorocaba", quantidade=50)

    enviado = json.loads(treg_fake["requisicoes"][0].content)
    assert enviado == {"query": "Gerente de Produção em Sorocaba", "category": "people",
                       "numResults": talent_fontes.MAXIMO_POR_BUSCA}
    assert resultado.custo_micro == 7000 and resultado.call_ids == ["call-exa"]
    assert len(resultado.perfis) == 1
    perfil = resultado.perfis[0]
    assert perfil["fonte"] == "exa"
    assert perfil["nome"] == "Maria Teste"
    assert perfil["cargo_atual"] == "Gerente de Produção"
    assert perfil["empresa_atual"] == "Plásticos Exemplo Ltda"
    assert perfil["localizacao"] == "Sorocaba, São Paulo, Brazil"
    assert perfil["linkedin_url"] == "https://br.linkedin.com/in/maria-teste-123/"
    assert perfil["experiencias"][0] == {"cargo": "Gerente de Produção", "empresa": "Plásticos Exemplo Ltda",
                                         "local": "Sorocaba, São Paulo, Brazil", "inicio": "2021-01", "fim": None}
    assert perfil["experiencias"][1]["fim"] == "2021-01"
    assert perfil["formacao"] == [{"curso": "Engenharia Mecânica", "instituicao": "Facens",
                                   "inicio": "2011", "fim": "2016"}]


def test_buscar_exa_exige_descricao(treg_fake):
    with pytest.raises(ValueError):
        talent_fontes.buscar_exa("   ")
    assert treg_fake["requisicoes"] == []


def test_buscar_icypeas_monta_filtros_e_paginacao(treg_fake):
    treg_fake["corpo"] = RESPOSTA_ICYPEAS
    treg_fake["headers"] = {"X-Treg-Cost-Micro": "380"}

    resultado = talent_fontes.buscar_icypeas(
        ["Gerente de Produção", " ", "Gerente Industrial"], ["Sorocaba"], quantidade=1, pagina="pagina-1",
    )

    enviado = json.loads(treg_fake["requisicoes"][0].content)
    assert enviado == {
        "query": {"currentJobTitle": {"include": ["Gerente de Produção", "Gerente Industrial"]},
                  "location": {"include": ["Sorocaba"]}},
        "pagination": {"size": 1, "token": "pagina-1"},
    }
    assert resultado.total_estimado == 263
    assert resultado.proxima_pagina == "pagina-2"
    perfil = resultado.perfis[0]
    assert perfil["nome"] == "João Exemplo"
    assert perfil["cargo_atual"] == "Gerente Industrial"
    assert perfil["empresa_atual"] == "Metalúrgica Exemplo"
    assert perfil["setor_empresa"] == "Metalurgia"
    assert perfil["experiencias"] == [{"cargo": "Gerente Industrial", "empresa": "Metalúrgica Exemplo",
                                       "local": None, "inicio": "2019-01", "fim": None}]


def test_buscar_icypeas_sem_resultados_encerra_paginacao(treg_fake):
    treg_fake["corpo"] = {"total": 0, "leads": [], "pagination": {"token": "x"}}
    resultado = talent_fontes.buscar_icypeas(["Gerente de Produção"])
    assert resultado.perfis == [] and resultado.proxima_pagina is None
    assert "location" not in json.loads(treg_fake["requisicoes"][0].content)["query"]


def test_buscar_icypeas_exige_cargo(treg_fake):
    with pytest.raises(ValueError):
        talent_fontes.buscar_icypeas(["", "  "])
    assert treg_fake["requisicoes"] == []


@pytest.mark.parametrize("url, esperado", [
    ("https://br.linkedin.com/in/jos%C3%A9-ferreira-123/?trk=x", "linkedin.com/in/josé-ferreira-123"),
    ("https://www.linkedin.com/in/Joao-Exemplo", "linkedin.com/in/joao-exemplo"),
    ("linkedin.com/in/fulano", "linkedin.com/in/fulano"),
    ("https://www.linkedin.com/company/arqplast", None),
    ("https://exa.ai/library/person/abc", None),
    ("https://fakelinkedin.com/in/x", None),
    (None, None),
])
def test_normalizar_linkedin(url, esperado):
    assert talent_fontes.normalizar_linkedin(url) == esperado


def test_mesclar_perfis_remove_a_mesma_pessoa_de_outro_provedor():
    exa = [{"fonte": "exa", "id_externo": "e1", "nome": "A", "linkedin_url": "https://br.linkedin.com/in/a/"}]
    icypeas = [
        {"fonte": "icypeas", "id_externo": "i1", "nome": "A", "linkedin_url": "https://www.linkedin.com/in/A"},
        {"fonte": "icypeas", "id_externo": "i2", "nome": "B", "linkedin_url": None},
    ]
    mesclados = talent_fontes.mesclar_perfis(exa, icypeas)
    assert [(p["fonte"], p["id_externo"]) for p in mesclados] == [("exa", "e1"), ("icypeas", "i2")]


# ---- Contato sob demanda ----

PERFIL_COM_LINKEDIN = {"fonte": "exa", "id_externo": "x", "nome": "Maria Teste",
                       "linkedin_url": "https://br.linkedin.com/in/maria-teste"}


@pytest.fixture()
def treg_por_endpoint(monkeypatch):
    """Responde conforme o endpoint chamado, no formato real do treg."""
    monkeypatch.setattr(config, "TREG_TOKEN", "token-teste")
    monkeypatch.setattr(config, "TREG_BASE_URL", "https://treg.teste")
    estado = {"respostas": {}, "requisicoes": []}

    def responder(requisicao: httpx.Request) -> httpx.Response:
        endpoint = requisicao.url.path.rsplit("/", 1)[-1]
        estado["requisicoes"].append((endpoint, json.loads(requisicao.content)))
        status, corpo, custo = estado["respostas"][endpoint]
        return httpx.Response(status, content=json.dumps(corpo).encode(), headers={"X-Treg-Cost-Micro": str(custo)})

    monkeypatch.setattr(treg_client, "_cliente_http",
                        lambda: httpx.Client(transport=httpx.MockTransport(responder)))
    return estado


@pytest.mark.parametrize("saida, status", [
    ({"valid": True, "status": "valid"}, "verificado"),
    ({"valid": False, "status": "invalid"}, "invalido"),
    ({"valid": False, "status": "catch_all"}, "nao_verificado"),
    ({"valid": False, "status": "unknown"}, "nao_verificado"),
    ({"valid": None, "status": None}, "nao_verificado"),
])
def test_buscar_email_encontra_e_verifica(treg_por_endpoint, saida, status):
    treg_por_endpoint["respostas"] = {
        "treg.people.email.find": (200, {"output": {"email": "Maria.Teste@Exemplo.com.br"}}, 4834),
        "treg.people.email.verify": (200, {"output": saida}, 100),
    }
    resultado = talent_fontes.buscar_email(PERFIL_COM_LINKEDIN)
    assert (resultado.valor, resultado.status, resultado.custo_micro) == ("maria.teste@exemplo.com.br", status, 4934)
    assert treg_por_endpoint["requisicoes"] == [
        ("treg.people.email.find", {"linkedin_url": "https://br.linkedin.com/in/maria-teste", "full_name": "Maria Teste"}),
        ("treg.people.email.verify", {"email": "maria.teste@exemplo.com.br"}),
    ]


def test_buscar_email_nao_encontrado_nem_verifica(treg_por_endpoint):
    treg_por_endpoint["respostas"] = {"treg.people.email.find": (200, {"output": {"email": None}}, 0)}
    resultado = talent_fontes.buscar_email(PERFIL_COM_LINKEDIN)
    assert (resultado.valor, resultado.status) == (None, "nao_encontrado")
    assert [r[0] for r in treg_por_endpoint["requisicoes"]] == ["treg.people.email.find"]


def test_falha_na_verificacao_mantem_email_nao_verificado(treg_por_endpoint):
    treg_por_endpoint["respostas"] = {
        "treg.people.email.find": (200, {"output": {"email": "a@b.com"}}, 4834),
        "treg.people.email.verify": (503, {"error": "treg_saturated"}, 0),
    }
    resultado = talent_fontes.buscar_email(PERFIL_COM_LINKEDIN)
    assert (resultado.valor, resultado.status, resultado.custo_micro) == ("a@b.com", "nao_verificado", 4834)


def test_buscar_telefone_envia_email_conhecido(treg_por_endpoint):
    treg_por_endpoint["respostas"] = {
        "treg.people.phone.find": (200, {"output": {"phone": "+5515999990000", "line_type": "mobile"}}, 4834)}
    resultado = talent_fontes.buscar_telefone(PERFIL_COM_LINKEDIN, "a@b.com")
    assert (resultado.valor, resultado.status, resultado.tipo_linha) == ("+5515999990000", "encontrado", "mobile")
    assert treg_por_endpoint["requisicoes"][0][1]["email"] == "a@b.com"
    treg_por_endpoint["respostas"]["treg.people.phone.find"] = (200, {"output": {"phone": None}}, 0)
    assert talent_fontes.buscar_telefone(PERFIL_COM_LINKEDIN).status == "nao_encontrado"


def test_contato_exige_linkedin(treg_por_endpoint):
    with pytest.raises(ValueError, match="LinkedIn"):
        talent_fontes.buscar_email({"nome": "Sem Link", "linkedin_url": None})
    assert treg_por_endpoint["requisicoes"] == []


def test_contato_acima_do_teto_vira_nao_encontrado_sem_custo(treg_por_endpoint):
    recusa = {"detail": {"error": "route_max_cost", "max_cost_micro": 100000, "cheapest_micro": 245000}}
    treg_por_endpoint["respostas"] = {"treg.people.phone.find": (402, recusa, 0), "treg.people.email.find": (402, recusa, 0)}
    telefone = talent_fontes.buscar_telefone(PERFIL_COM_LINKEDIN)
    email = talent_fontes.buscar_email(PERFIL_COM_LINKEDIN)
    assert (telefone.valor, telefone.status, telefone.custo_micro) == (None, "acima_do_teto", 0)
    assert (email.valor, email.status) == (None, "acima_do_teto")


def test_saldo_insuficiente_continua_erro(treg_por_endpoint):
    treg_por_endpoint["respostas"] = {"treg.people.phone.find": (402, {"detail": "insufficient balance"}, 0)}
    with pytest.raises(treg_client.TregError, match="Saldo do treg insuficiente") as erro:
        talent_fontes.buscar_telefone(PERFIL_COM_LINKEDIN)
    assert erro.value.codigo is None


def test_erro_route_max_cost_tem_mensagem_propria(treg_fake):
    treg_fake["status"] = 402
    treg_fake["corpo"] = {"detail": {"error": "route_max_cost"}}
    with pytest.raises(treg_client.TregError, match="custam mais que o teto") as erro:
        treg_client.chamar("exa.people.search", {"query": "x"})
    assert erro.value.codigo == "route_max_cost"
