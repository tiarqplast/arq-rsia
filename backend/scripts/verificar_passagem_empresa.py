"""Verifica, para os candidatos ainda não verificados, se já trabalharam na
Arqplast (alerta no card do Pipeline — ver app/passagem_empresa.py).

Uso, a partir de backend/:
    .venv/bin/python scripts/verificar_passagem_empresa.py          # só os não verificados
    .venv/bin/python scripts/verificar_passagem_empresa.py --todos  # refaz todos

Serve também para tentar de novo os que ficaram sem resultado porque a IAAP
falhou na hora do cadastro. A IA só é chamada para currículos que citam a
empresa.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models import Candidato  # noqa: E402
from app.passagem_empresa import atualizar_passagem_empresa  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--todos", action="store_true", help="refaz também os já verificados")
    args = parser.parse_args()

    db = SessionLocal()
    consulta = db.query(Candidato.id)
    if not args.todos:
        consulta = consulta.filter(Candidato.passagem_empresa.is_(None))
    ids = [candidato_id for (candidato_id,) in consulta.order_by(Candidato.id).all()]
    db.close()

    print(f"Verificando {len(ids)} candidato(s)…")
    for candidato_id in ids:
        atualizar_passagem_empresa(candidato_id)

    db = SessionLocal()
    sim = db.query(Candidato).filter(Candidato.passagem_empresa == "sim").order_by(Candidato.id).all()
    pendentes = db.query(Candidato).filter(Candidato.passagem_empresa.is_(None)).count()
    print(f"Já trabalharam na empresa: {len(sim)} — ids {[c.id for c in sim]}")
    print(f"Sem resultado (IA falhou; rode de novo): {pendentes}")
    db.close()


if __name__ == "__main__":
    main()
