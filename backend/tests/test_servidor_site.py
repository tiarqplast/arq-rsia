"""Bloqueios do servidor estático (servidor_site.py, na raiz do projeto):
arquivos internos nunca podem ser servidos, nem com o caminho codificado."""
import importlib.util
import os

import pytest

_CAMINHO = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "servidor_site.py")
_spec = importlib.util.spec_from_file_location("servidor_site", _CAMINHO)
servidor_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(servidor_site)


@pytest.mark.parametrize("caminho", [
    "/README.md",
    "/PENDENCIAS_TECNICAS.md",
    "/MELHORIAS.md",
    "/sistema%20vagas%20progresso.md",
    "/readme.MD",
    "/README%2Emd",
    "/README%252Emd",
    "/README.md?x=1",
    "/backend/.env",
    "/%2562ackend/.env",
    "/.git/HEAD",
    "/backend/backups/arq-rsia.dump",
    "/servidor_site.py",
    "/SERVIDOR_SITE.PY",
    "/servidor_site%2Epy",
    "/deploy/",
    "/deploy/deploy.sh",
    "/deploy/arq-rsia-backup.service",
    "/%64eploy/deploy.sh",
    "/Deploy/../deploy/deploy.sh",
    "/__pycache__/",
    "/__pycache__/servidor_site.cpython-312.pyc",
    "/qualquer/__pycache__/x.pyc",
    "/script.py",
    "/package.json",
    "/package-lock.json",
])
def test_arquivos_internos_sao_bloqueados(caminho):
    assert servidor_site._caminho_publico(caminho) is None


@pytest.mark.parametrize("caminho", ["/", "/index.html", "/vagas.html", "/politica-privacidade.html", "/logo-completa.png"])
def test_paginas_publicas_continuam_liberadas(caminho):
    assert servidor_site._caminho_publico(caminho) is not None
