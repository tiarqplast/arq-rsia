from app.cargos_aderentes import (
    normalizar_cargos_aderentes,
    pontuar_aderencia_cargo,
    serializar_cargos_aderentes,
)


def test_normaliza_remove_duplicados_e_limita_cargos_aderentes():
    cargos = normalizar_cargos_aderentes([
        "  Operador de Produção  ",
        "operador de producao",
        "Auxiliar Industrial",
        "Almoxarife",
        "Conferente",
        "Assistente de Logística",
        "Sexto cargo",
    ])

    assert cargos == [
        "Operador de Produção",
        "Auxiliar Industrial",
        "Almoxarife",
        "Conferente",
        "Assistente de Logística",
    ]
    assert serializar_cargos_aderentes(cargos) == (
        '["Operador de Produção", "Auxiliar Industrial", "Almoxarife", '
        '"Conferente", "Assistente de Logística"]'
    )


def test_json_invalido_de_cargos_aderentes_e_tratado_como_lista_vazia():
    assert normalizar_cargos_aderentes("não é json") == []
    assert serializar_cargos_aderentes("não é json") is None


def test_pontua_correspondencia_de_titulos_sem_confundir_funcoes_distintas():
    assert pontuar_aderencia_cargo("Operador de Produção", "Operador de Produção") == 100
    assert pontuar_aderencia_cargo("Operador de Produção II", "Operador de Produção") >= 60
    assert pontuar_aderencia_cargo("Operador de Produção", "Operador de Máquina") < 60
    assert pontuar_aderencia_cargo("Analista de RH", "Analista de Recursos Humanos") < 60
