import json

from sqlalchemy.orm import sessionmaker

from app.avaliacao_iaap import calcular_resultado
from app.models import AnaliseCompatibilidadeHistorico, AnaliseIAAPJob, Candidatura, PerfilVaga, SugestaoVagaIAAP
from app.routers.vagas import _herdar_avaliacao_do_perfil, atualizar_vaga, criar_vaga as criar_vaga_api
from app.schemas import VagaCreate, VagaUpdate


def test_calculo_ponderado_e_feito_pelo_backend(criar_vaga):
    vaga = criar_vaga(
        peso_indispensaveis=50, peso_desejaveis=10, peso_formacao=10,
        peso_experiencia=20, peso_localizacao=10, nota_minima_iaap=70,
    )
    resultado = calcular_resultado(vaga, {
        "criterios": {
            "indispensaveis": 100, "desejaveis": 50, "formacao": 50,
            "experiencia": 50, "localizacao": 50,
        },
        "eliminatorios_atendidos": True,
    })
    assert resultado["pontuacao"] == 75
    assert resultado["elegivel"] is True


def test_eliminatorio_bloqueia_mesmo_com_nota_alta(criar_vaga):
    vaga = criar_vaga(requisitos_eliminatorios="CNH D")
    resultado = calcular_resultado(vaga, {
        "criterios": {criterio: 100 for criterio in (
            "indispensaveis", "desejaveis", "formacao", "experiencia", "localizacao"
        )},
        "eliminatorios_atendidos": False,
        "motivos_eliminacao": ["CNH D não comprovada"],
    })
    assert resultado["pontuacao"] == 100
    assert resultado["elegivel"] is False
    assert resultado["motivos_eliminacao"] == ["CNH D não comprovada"]


def test_heranca_copia_snapshot_do_perfil():
    perfil = PerfilVaga(
        titulo="Operador", area="Produção", descricao="Perfil",
        peso_indispensaveis=55, peso_desejaveis=5, peso_formacao=5,
        peso_experiencia=15, peso_localizacao=20, nota_minima_iaap=72,
        requisitos_eliminatorios="Ter CNH D",
    )
    dados = {"pesos_iaap_personalizados": False}
    _herdar_avaliacao_do_perfil(dados, perfil)
    assert dados["peso_indispensaveis"] == 55
    assert dados["peso_localizacao"] == 20
    assert dados["nota_minima_iaap"] == 72
    assert dados["requisitos_eliminatorios"] == "Ter CNH D"


def test_vaga_herda_regua_do_perfil(
    db_session, criar_recrutador
):
    perfil = PerfilVaga(
        titulo="Operador com régua", area="Produção", descricao="Perfil",
        peso_indispensaveis=55, peso_desejaveis=5, peso_formacao=5,
        peso_experiencia=15, peso_localizacao=20, nota_minima_iaap=72,
        requisitos_eliminatorios="Disponibilidade para o terceiro turno",
    )
    db_session.add(perfil)
    db_session.commit()
    admin = criar_recrutador()
    vaga = criar_vaga_api(VagaCreate(**{
        "titulo": "Operador", "perfil_vaga_id": perfil.id, "area": "Produção",
        "descricao": "Descrição", "requisitos_indispensaveis": "Experiência",
        "status": "rascunho", "pesos_iaap_personalizados": False,
    }), db_session, admin)
    assert vaga.peso_indispensaveis == 55
    assert vaga.peso_localizacao == 20
    assert vaga.nota_minima_iaap == 72
    assert vaga.requisitos_eliminatorios == "Disponibilidade para o terceiro turno"


def test_alterar_regua_incrementa_versao(
    db_session, criar_vaga, criar_recrutador
):
    vaga = criar_vaga(status="rascunho")
    admin = criar_recrutador()
    atualizada = atualizar_vaga(
        vaga.id,
        VagaUpdate(peso_indispensaveis=45, peso_desejaveis=15),
        db_session,
        admin,
    )
    assert atualizada.avaliacao_iaap_versao == 2


def test_alterar_titulo_ou_area_incrementa_versao(
    db_session, criar_vaga, criar_recrutador
):
    vaga = criar_vaga(titulo="Título anterior", area="Área anterior", status="rascunho")
    admin = criar_recrutador()

    atualizar_vaga(vaga.id, VagaUpdate(titulo="Título novo"), db_session, admin)
    assert vaga.avaliacao_iaap_versao == 2

    atualizar_vaga(vaga.id, VagaUpdate(area="Área nova"), db_session, admin)
    assert vaga.avaliacao_iaap_versao == 3


def test_prompt_pipeline_informa_area_e_localizacao_da_vaga(criar_vaga, criar_candidato):
    from app.routers.candidaturas import _montar_prompt_aderencia

    vaga = criar_vaga(area="Produção", localizacao="Boituva - SP", horario_trabalho="Turno noturno")
    candidato = criar_candidato(cidade="Tatuí", estado="SP")
    prompt = _montar_prompt_aderencia(vaga, candidato, "Currículo de teste")

    assert "Área da vaga: Produção" in prompt
    assert "Localização da vaga: Boituva - SP" in prompt
    assert "Horário de trabalho da vaga: Turno noturno" in prompt
    assert "Cidade/UF do candidato (cadastro): Tatuí / SP" in prompt


def test_triagem_persiste_snapshot_e_historico(
    db_session, criar_candidato, criar_vaga, monkeypatch
):
    import app.routers.candidatos as candidatos_router

    candidato = criar_candidato()
    vaga = criar_vaga(
        peso_indispensaveis=50, peso_desejaveis=10, peso_formacao=10,
        peso_experiencia=20, peso_localizacao=10,
    )
    monkeypatch.setattr(
        candidatos_router,
        "SessionLocal",
        sessionmaker(bind=db_session.bind, autoflush=False, autocommit=False),
    )
    resposta = json.dumps([{
        "vaga_id": vaga.id,
        "criterios": {
            "indispensaveis": 100, "desejaveis": 50, "formacao": 50,
            "experiencia": 50, "localizacao": 50,
        },
        "eliminatorios_atendidos": True,
        "motivos_eliminacao": [],
        "justificativa": "Compatível",
        "pontos_fortes": ["Experiência"],
        "pontos_atencao": [],
    }])

    candidatos_router._persistir_sugestoes_iaap(candidato.id, {vaga.id}, resposta)

    db_session.expire_all()
    sugestao = db_session.query(SugestaoVagaIAAP).one()
    historico = db_session.query(AnaliseCompatibilidadeHistorico).one()
    assert sugestao.pontuacao == 75
    assert sugestao.avaliacao_versao == vaga.avaliacao_iaap_versao
    assert json.loads(historico.configuracao)["pesos"]["indispensaveis"] == 50
    assert historico.pontuacao == 75


def test_pipeline_usa_mesma_regua_e_guarda_historico(
    db_session, criar_candidato, criar_vaga, criar_candidatura, monkeypatch, mock_ollama
):
    import app.routers.candidaturas as candidaturas_router

    vaga = criar_vaga(
        peso_indispensaveis=50, peso_desejaveis=10, peso_formacao=10,
        peso_experiencia=20, peso_localizacao=10,
    )
    candidato = criar_candidato(curriculo_arquivo="curriculo.pdf")
    candidatura = criar_candidatura(candidato, vaga)
    db_session.add(AnaliseIAAPJob(
        candidatura_id=candidatura.id, status="pendente", solicitado_por="RH",
    ))
    db_session.commit()
    monkeypatch.setattr(
        candidaturas_router,
        "SessionLocal",
        sessionmaker(bind=db_session.bind, autoflush=False, autocommit=False),
    )

    assert candidaturas_router.processar_proxima_analise_iaap() is True

    db_session.expire_all()
    atualizada = db_session.get(Candidatura, candidatura.id)
    historico = db_session.query(AnaliseCompatibilidadeHistorico).filter_by(
        candidatura_id=candidatura.id, origem="pipeline",
    ).one()
    assert atualizada.analise_aderencia_pontuacao == 88
    assert atualizada.analise_aderencia_versao == vaga.avaliacao_iaap_versao
    assert historico.pontuacao == 88
