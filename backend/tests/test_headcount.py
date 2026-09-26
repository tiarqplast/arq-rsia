def _admin(criar_recrutador, token_recrutador):
    return token_recrutador(criar_recrutador())


def _criar_org(client, headers, nome="SESMT"):
    resposta = client.post("/api/headcount/organogramas", json={"nome": nome}, headers=headers)
    assert resposta.status_code == 201
    return resposta.json()


def _criar_no(client, headers, org_id, tipo, nome, parent_id=None, **extras):
    resposta = client.post(
        f"/api/headcount/organogramas/{org_id}/nos",
        json={"tipo": tipo, "nome": nome, "parent_id": parent_id, **extras},
        headers=headers,
    )
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _criar_unidade(client, headers, org_id, nome="ARQ1"):
    return _criar_no(client, headers, org_id, "unidade", nome, cor="azul")


def test_fluxo_completo_organograma_e_busca_global(client, criar_recrutador, token_recrutador):
    headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, headers)
    unidade = _criar_unidade(client, headers, org["id"])
    departamento = _criar_no(client, headers, org["id"], "departamento", "Industrial", unidade["id"])
    setor = _criar_no(client, headers, org["id"], "setor", "Injeção", departamento["id"])
    cargo = _criar_no(client, headers, org["id"], "cargo", "Supervisor", setor["id"])
    assert cargo["cor"] == "branco"
    colaborador = _criar_no(
        client, headers, org["id"], "colaborador", "Maria Silva", cargo["id"],
        email="maria@arqplast.com.br", matricula="ARQ-001", posicao_x=700, posicao_y=400,
    )

    nos = client.get(f"/api/headcount/organogramas/{org['id']}/nos", headers=headers).json()
    assert [item["tipo"] for item in nos] == ["unidade", "departamento", "setor", "cargo", "colaborador"]
    assert nos[-1]["posicao_x"] == 700

    busca = client.get("/api/headcount/colaboradores/busca?q=ARQ-001", headers=headers)
    assert busca.status_code == 200
    assert busca.json()[0]["id"] == colaborador["id"]
    assert busca.json()[0]["caminho"] == ["Industrial", "Injeção", "Supervisor"]
    assert busca.json()[0]["unidade"] == "ARQ1"

    colorido = client.put(f"/api/headcount/nos/{cargo['id']}", json={"cor": "azul"}, headers=headers)
    assert colorido.status_code == 200
    assert colorido.json()["cor"] == "azul"
    azul_claro = client.put(f"/api/headcount/nos/{cargo['id']}", json={"cor": "azul_claro"}, headers=headers)
    assert azul_claro.status_code == 200
    assert azul_claro.json()["cor"] == "azul_claro"
    assert client.put(f"/api/headcount/nos/{cargo['id']}", json={"cor": "roxo"}, headers=headers).status_code == 400


def test_cadastrar_colaborador_e_novo_cargo_no_mesmo_fluxo(client, criar_recrutador, token_recrutador):
    headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, headers)
    unidade = _criar_unidade(client, headers, org["id"])

    resposta = client.post(
        f"/api/headcount/organogramas/{org['id']}/colaboradores",
        json={
            "nome": "João Técnico",
            "email": "joao@teste.com",
            "novo_cargo_nome": "Técnico de Segurança",
            "novo_cargo_parent_id": unidade["id"],
            "cargo_posicao_x": 320,
            "cargo_posicao_y": 180,
        },
        headers=headers,
    )
    assert resposta.status_code == 201, resposta.text
    colaborador = resposta.json()
    nos = client.get(f"/api/headcount/organogramas/{org['id']}/nos", headers=headers).json()
    cargo = next(item for item in nos if item["tipo"] == "cargo" and item["nome"] == "Técnico de Segurança")
    assert cargo["parent_id"] == unidade["id"]
    assert cargo["posicao_x"] == 320
    assert colaborador["parent_id"] == cargo["id"]

    outro = client.post(
        f"/api/headcount/organogramas/{org['id']}/colaboradores",
        json={"nome": "Maria Técnica", "cargo_id": cargo["id"]}, headers=headers,
    )
    assert outro.status_code == 201
    assert outro.json()["parent_id"] == cargo["id"]

    invalido = client.post(
        f"/api/headcount/organogramas/{org['id']}/colaboradores",
        json={"nome": "Cadastro incompleto", "novo_cargo_nome": "Cargo órfão"}, headers=headers,
    )
    assert invalido.status_code == 400
    nos_finais = client.get(f"/api/headcount/organogramas/{org['id']}/nos", headers=headers).json()
    assert not any(item["nome"] == "Cargo órfão" for item in nos_finais)


def test_arrastar_vincular_e_impedir_ciclo(client, criar_recrutador, token_recrutador):
    headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, headers)
    unidade = _criar_unidade(client, headers, org["id"])
    diretoria = _criar_no(client, headers, org["id"], "departamento", "Diretoria", unidade["id"])
    operacao = _criar_no(client, headers, org["id"], "departamento", "Operação", unidade["id"])

    movido = client.put(
        f"/api/headcount/nos/{operacao['id']}",
        json={"parent_id": diretoria["id"], "posicao_x": 320, "posicao_y": 240}, headers=headers,
    )
    assert movido.status_code == 200
    assert movido.json()["parent_id"] == diretoria["id"]

    ciclo = client.put(f"/api/headcount/nos/{diretoria['id']}", json={"parent_id": operacao["id"]}, headers=headers)
    assert ciclo.status_code == 400
    assert "ciclo" in ciclo.json()["detail"]


def test_regras_de_hierarquia_e_exclusao_protegida(client, criar_recrutador, token_recrutador):
    headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, headers)
    unidade = _criar_unidade(client, headers, org["id"])
    departamento = _criar_no(client, headers, org["id"], "departamento", "RH", unidade["id"])
    cargo = _criar_no(client, headers, org["id"], "cargo", "Analista", departamento["id"])
    cargo_direto_unidade = _criar_no(client, headers, org["id"], "cargo", "Coordenador", unidade["id"])
    assert cargo_direto_unidade["parent_id"] == unidade["id"]

    unidade_vinculada = _criar_no(client, headers, org["id"], "unidade", "ARQ2", departamento["id"])
    assert unidade_vinculada["parent_id"] == departamento["id"]
    vinculada_ao_cargo = client.put(
        f"/api/headcount/nos/{unidade_vinculada['id']}", json={"parent_id": cargo["id"]}, headers=headers,
    )
    assert vinculada_ao_cargo.status_code == 200
    assert vinculada_ao_cargo.json()["parent_id"] == cargo["id"]
    nivel_principal = client.put(
        f"/api/headcount/nos/{unidade_vinculada['id']}", json={"parent_id": None}, headers=headers,
    )
    assert nivel_principal.status_code == 200
    assert nivel_principal.json()["parent_id"] is None
    rotacao_unidade = client.put(
        f"/api/headcount/nos/{unidade['id']}", json={"parent_id": cargo["id"]}, headers=headers,
    )
    assert rotacao_unidade.status_code == 200
    assert rotacao_unidade.json()["parent_id"] == cargo["id"]
    nos_apos_rotacao = client.get(f"/api/headcount/organogramas/{org['id']}/nos", headers=headers).json()
    departamento_apos_rotacao = next(item for item in nos_apos_rotacao if item["id"] == departamento["id"])
    assert departamento_apos_rotacao["parent_id"] is None
    assert client.put(f"/api/headcount/nos/{unidade['id']}", json={"parent_id": None}, headers=headers).status_code == 200

    colaborador_sem_cargo = client.post(
        f"/api/headcount/organogramas/{org['id']}/nos",
        json={"tipo": "colaborador", "nome": "Pessoa", "parent_id": departamento["id"]}, headers=headers,
    )
    assert colaborador_sem_cargo.status_code == 400

    exclusao = client.delete(f"/api/headcount/nos/{departamento['id']}", headers=headers)
    assert exclusao.status_code == 400
    assert "subordinados" in exclusao.json()["detail"]
    assert client.delete(f"/api/headcount/nos/{cargo['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/headcount/nos/{departamento['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/headcount/nos/{cargo_direto_unidade['id']}", headers=headers).status_code == 204


def test_unidades_validas_e_permissoes(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    admin_headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, admin_headers)
    invalida = client.post(f"/api/headcount/organogramas/{org['id']}/nos", json={"tipo": "unidade", "nome": "ARQ3"}, headers=admin_headers)
    assert invalida.status_code == 400
    _criar_unidade(client, admin_headers, org["id"], "ARQ2")
    duplicada = client.post(f"/api/headcount/organogramas/{org['id']}/nos", json={"tipo": "unidade", "nome": "ARQ2"}, headers=admin_headers)
    assert duplicada.status_code == 409

    criar_perfil_acesso("headcount_ver", headcount="visualizar")
    leitor = criar_recrutador(email="leitor@teste.com", perfil="headcount_ver")
    headers = token_recrutador(leitor)
    assert client.get("/api/headcount/organogramas", headers=headers).status_code == 200
    assert client.post("/api/headcount/organogramas", json={"nome": "SESMT"}, headers=headers).status_code == 403


def test_valores_nulos_e_busca_vazia_sao_recusados_sem_erro_interno(client, criar_recrutador, token_recrutador):
    headers = _admin(criar_recrutador, token_recrutador)
    org = _criar_org(client, headers)
    unidade = _criar_unidade(client, headers, org["id"])
    departamento = _criar_no(client, headers, org["id"], "departamento", "Financeiro", unidade["id"])

    assert client.put(f"/api/headcount/organogramas/{org['id']}", json={"nome": None}, headers=headers).status_code == 400
    assert client.put(f"/api/headcount/nos/{unidade['id']}", json={"nome": None}, headers=headers).status_code == 400
    assert client.put(f"/api/headcount/nos/{departamento['id']}", json={"nome": None}, headers=headers).status_code == 400
    assert client.put(f"/api/headcount/nos/{departamento['id']}", json={"posicao_x": None}, headers=headers).status_code == 400
    assert client.get("/api/headcount/colaboradores/busca?q=%20%20", headers=headers).status_code == 400


def test_perfil_recrutador_edita_headcount_por_padrao(client, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_perfil_acesso("recrutador")
    recrutador = criar_recrutador(perfil="recrutador")
    resposta = client.post(
        "/api/headcount/organogramas", json={"nome": "Administrativo"},
        headers=token_recrutador(recrutador),
    )
    assert resposta.status_code == 201
