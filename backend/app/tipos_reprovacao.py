import json

from sqlalchemy.orm import Session

from .models import ConfiguracaoSistema


CHAVE_TIPOS_REPROVACAO = "reprovacao.tipos"
TIPOS_REPROVACAO_PADRAO = [
    "Reprovação pela Diretoria",
    "Sem experiência na indústria de plástico",
]


def normalizar_nome_tipo_reprovacao(nome: str) -> str:
    return " ".join((nome or "").strip().split())


def listar_tipos_reprovacao(db: Session) -> list[str]:
    registro = db.get(ConfiguracaoSistema, CHAVE_TIPOS_REPROVACAO)
    if not registro:
        return list(TIPOS_REPROVACAO_PADRAO)
    try:
        valores = json.loads(registro.valor)
    except (TypeError, json.JSONDecodeError):
        return list(TIPOS_REPROVACAO_PADRAO)
    if not isinstance(valores, list):
        return list(TIPOS_REPROVACAO_PADRAO)
    resultado = []
    vistos = set()
    for valor in valores:
        nome = normalizar_nome_tipo_reprovacao(valor if isinstance(valor, str) else "")
        chave = nome.casefold()
        if nome and chave not in vistos:
            resultado.append(nome)
            vistos.add(chave)
    return resultado or list(TIPOS_REPROVACAO_PADRAO)


def salvar_tipos_reprovacao(db: Session, tipos: list[str], atualizado_por: str | None = None) -> None:
    registro = db.get(ConfiguracaoSistema, CHAVE_TIPOS_REPROVACAO)
    valor = json.dumps(tipos, ensure_ascii=False)
    if registro:
        registro.valor = valor
        registro.atualizado_por = atualizado_por
    else:
        db.add(ConfiguracaoSistema(
            chave=CHAVE_TIPOS_REPROVACAO,
            valor=valor,
            atualizado_por=atualizado_por,
        ))


def garantir_tipos_reprovacao_padrao(db: Session) -> None:
    if db.get(ConfiguracaoSistema, CHAVE_TIPOS_REPROVACAO):
        return
    salvar_tipos_reprovacao(db, list(TIPOS_REPROVACAO_PADRAO))
    db.commit()


def obter_tipo_reprovacao_valido(db: Session, nome_informado: str | None) -> str | None:
    procurado = normalizar_nome_tipo_reprovacao(nome_informado or "").casefold()
    if not procurado:
        return None
    return next((nome for nome in listar_tipos_reprovacao(db) if nome.casefold() == procurado), None)
