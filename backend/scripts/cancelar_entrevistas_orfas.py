"""Cancela entrevistas que ficaram "agendadas" depois que o candidato saiu da
etapa Entrevista (reprovado, Banco de Talentos ou regressão) — elas
continuavam aparecendo na Agenda de Entrevistas. Desde a correção em
routers/candidaturas.py isso é feito na própria movimentação; este script
acerta os registros antigos.

Uso, a partir de backend/:
    .venv/bin/python scripts/cancelar_entrevistas_orfas.py            # só lista
    .venv/bin/python scripts/cancelar_entrevistas_orfas.py --aplicar  # cancela

Entrevistas que já estavam no Outlook também têm o evento cancelado lá.
"""
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import outlook_agenda  # noqa: E402
from app.auditoria import registrar_auditoria  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Candidato, Candidatura, Entrevista  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--aplicar", action="store_true", help="cancela as entrevistas listadas")
    args = parser.parse_args()

    db = SessionLocal()
    orfas = (
        db.query(Entrevista, Candidatura, Candidato)
        .join(Candidatura, Entrevista.candidatura_id == Candidatura.id)
        .join(Candidato, Candidatura.candidato_id == Candidato.id)
        .filter(Entrevista.status == "agendada", Candidatura.status != "entrevista")
        .order_by(Entrevista.data_hora)
        .all()
    )
    print(f"{len(orfas)} entrevista(s) agendada(s) de candidatos fora da etapa Entrevista:")
    for entrevista, candidatura, candidato in orfas:
        print(
            f"  #{entrevista.id}  {entrevista.data_hora:%d/%m/%Y %H:%M}  {candidato.nome}"
            f"  (candidatura #{candidatura.id}: {candidatura.status}; Outlook: {entrevista.outlook_status})"
        )
    if not args.aplicar or not orfas:
        if orfas:
            print("Nada foi alterado. Rode com --aplicar para cancelar.")
        db.close()
        return

    sincronizar = []
    for entrevista, candidatura, _candidato in orfas:
        entrevista.status = "cancelada"
        entrevista.atualizado_em = datetime.utcnow()
        registrar_auditoria(
            db, "cancelou entrevista", "entrevista", entrevista.id,
            f"Entrevista de {entrevista.data_hora:%d/%m/%Y às %H:%M} cancelada: "
            f"a candidatura #{candidatura.id} já não estava na etapa Entrevista ({candidatura.status}).",
            "Sistema (correção)",
        )
        if outlook_agenda.precisa_sincronizar(entrevista):
            entrevista.outlook_status = "pendente"
            sincronizar.append(entrevista.id)
    db.commit()
    db.close()
    for entrevista_id in sincronizar:
        outlook_agenda.sincronizar_entrevista(entrevista_id, "Sistema (correção)")
    print(f"{len(orfas)} entrevista(s) cancelada(s); {len(sincronizar)} evento(s) cancelado(s) no Outlook.")


if __name__ == "__main__":
    main()
