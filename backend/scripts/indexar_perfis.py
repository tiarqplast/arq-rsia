"""Extrai as experiências profissionais dos currículos ainda não indexados,
base da busca inteligente do Banco de Talentos (ver app/perfil_profissional.py).

Uso, a partir de backend/:
    .venv/bin/python scripts/indexar_perfis.py          # só os não indexados
    .venv/bin/python scripts/indexar_perfis.py --todos  # refaz todos

Serve também para tentar de novo os que ficaram sem índice porque a IAAP
falhou logo após o upload; em produção, deploy/arq-rsia-indexacao.timer roda
este script todo dia às 03:00. Cada currículo é uma chamada à IA.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models import Candidato, CandidatoExperiencia  # noqa: E402
from app.perfil_profissional import indexar_candidato  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--todos", action="store_true", help="refaz também os já indexados")
    args = parser.parse_args()

    db = SessionLocal()
    consulta = db.query(Candidato.id).filter(Candidato.curriculo_arquivo.isnot(None))
    if not args.todos:
        consulta = consulta.filter(Candidato.perfil_indexado_em.is_(None))
    ids = [candidato_id for (candidato_id,) in consulta.order_by(Candidato.id).all()]
    db.close()

    print(f"Indexando {len(ids)} currículo(s)…")
    for posicao, candidato_id in enumerate(ids, start=1):
        print(f"[{posicao}/{len(ids)}] candidato {candidato_id}", flush=True)
        indexar_candidato(candidato_id)

    db = SessionLocal()
    pendentes = (
        db.query(Candidato)
        .filter(Candidato.curriculo_arquivo.isnot(None), Candidato.perfil_indexado_em.is_(None))
        .count()
    )
    print(f"Experiências registradas: {db.query(CandidatoExperiencia).count()}")
    print(f"Sem índice (IA falhou; rode de novo): {pendentes}")
    db.close()


if __name__ == "__main__":
    main()
