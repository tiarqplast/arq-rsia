"""Normaliza gênero, estado civil, PCD, filhos e data de nascimento dos
candidatos já cadastrados (ex.: "|Masculino" → "Masculino",
"|22/05/1969" → "22/05/1969"), com a mesma regra usada hoje pelas rotas
(app/dados_candidato.py).

Uso, a partir de backend/:
    .venv/bin/python scripts/normalizar_dados_candidatos.py            # só lista
    .venv/bin/python scripts/normalizar_dados_candidatos.py --aplicar  # corrige

Valores que não podem ser corrigidos automaticamente (ex.: ano 1673) não são
alterados: aparecem em "Revisar manualmente" para correção pela edição do
candidato no Banco de Talentos.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.auditoria import registrar_auditoria  # noqa: E402
from app.dados_candidato import OPCOES, ROTULOS, DadoInvalido, normalizar_nascimento, normalizar_opcao  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Candidato  # noqa: E402

CAMPOS = [*OPCOES, "nascimento"]


def _normalizar(campo, valor):
    return normalizar_nascimento(valor) if campo == "nascimento" else normalizar_opcao(campo, valor)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--aplicar", action="store_true", help="grava as correções")
    args = parser.parse_args()

    db = SessionLocal()
    correcoes = []  # (candidato, campo, antes, depois)
    revisar = []  # (candidato, campo, valor, motivo)
    for candidato in db.query(Candidato).order_by(Candidato.id):
        for campo in CAMPOS:
            atual = getattr(candidato, campo)
            try:
                novo = _normalizar(campo, atual)
            except DadoInvalido as erro:
                revisar.append((candidato, campo, atual, str(erro)))
                continue
            if novo != atual:
                correcoes.append((candidato, campo, atual, novo))

    print(f"{len(correcoes)} valor(es) a normalizar:")
    for candidato, campo, antes, depois in correcoes:
        print(f"  candidato #{candidato.id}  {ROTULOS[campo]}: {antes!r} → {depois!r}")
    if revisar:
        print(f"Revisar manualmente ({len(revisar)}), não serão alterados:")
        for candidato, campo, valor, motivo in revisar:
            print(f"  candidato #{candidato.id}  {ROTULOS[campo]}: {valor!r} — {motivo}")

    if not args.aplicar or not correcoes:
        if correcoes:
            print("Nada foi alterado. Rode com --aplicar para corrigir.")
        db.close()
        return

    por_candidato = {}
    for candidato, campo, antes, depois in correcoes:
        setattr(candidato, campo, depois)
        por_candidato.setdefault(candidato.id, []).append(f"{ROTULOS[campo]}: {antes!r} → {depois!r}")
    for candidato_id, mudancas in por_candidato.items():
        registrar_auditoria(
            db, "normalizou cadastro", "candidato", candidato_id,
            "Normalização de dados importados — " + "; ".join(mudancas) + ".",
            "Sistema (correção)",
        )
    db.commit()
    db.close()
    print(f"{len(correcoes)} valor(es) normalizado(s) em {len(por_candidato)} candidato(s).")


if __name__ == "__main__":
    main()
