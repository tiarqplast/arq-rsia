"""Lê a caixa de seleção e importa os currículos anexados (ver
app/email_curriculos.py). Rodado a cada 5 min pelo timer
deploy/arq-rsia-email-curriculos.timer; o intervalo efetivo é o configurado
pelo admin em Configurações.

Uso, a partir de backend/:
    .venv/bin/python scripts/processar_email_curriculos.py          # respeita o intervalo
    .venv/bin/python scripts/processar_email_curriculos.py --agora  # ignora o intervalo
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.email_curriculos import processar_caixa  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agora", action="store_true", help="ignora o intervalo configurado")
    args = parser.parse_args()
    resultado = processar_caixa(forcar=args.agora)
    if resultado.get("executado"):
        print(json.dumps(resultado, ensure_ascii=False))
    return 1 if resultado.get("erro") else 0


if __name__ == "__main__":
    raise SystemExit(main())
