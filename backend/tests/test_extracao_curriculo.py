"""Extração de texto de currículo com as ferramentas reais do servidor:
OCR (pdftoppm + Tesseract) para PDF digitalizado e LibreOffice para .doc.
Os arquivos de teste são gerados na hora pelo próprio LibreOffice."""

import shutil
import subprocess
import zlib

import pypdf
import pytest
from fastapi import HTTPException

from app import ia_utils

SOFFICE = shutil.which("soffice")
pytestmark = pytest.mark.skipif(
    not (SOFFICE and shutil.which("pdftoppm") and shutil.which("tesseract")),
    reason="LibreOffice, poppler-utils ou Tesseract não instalados",
)

CURRICULO = "Maria Aparecida Souza\nOperadora de Injetora\nExperiencia na Arqplast Industria de Plasticos\n"


def _converter(origem, filtro, pasta):
    subprocess.run(
        [SOFFICE, f"-env:UserInstallation=file://{pasta}/perfil", "--headless",
         "--convert-to", filtro, "--outdir", str(pasta), str(origem)],
        check=True, capture_output=True, timeout=120,
    )
    return pasta / (origem.stem + "." + filtro.split(":")[0])


def _pdf_so_imagem(pdf_texto, pasta, dpi):
    """Simula um scan: rasteriza o PDF e monta um PDF novo que só contém a
    imagem (PGM em tons de cinza, sem camada de texto)."""
    subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-singlefile", str(pdf_texto), str(pasta / "scan")],
                   check=True, timeout=60)
    dados = (pasta / "scan.pgm").read_bytes()
    _, largura, altura, _maximo, pixels = dados.split(maxsplit=4)
    largura, altura = int(largura), int(altura)
    imagem = zlib.compress(pixels)
    pontos = (largura * 72 // dpi, altura * 72 // dpi)
    conteudo = f"q {pontos[0]} 0 0 {pontos[1]} 0 0 cm /Im0 Do Q".encode()
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pontos[0]} {pontos[1]}] "
        f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>".encode(),
        f"<< /Type /XObject /Subtype /Image /Width {largura} /Height {altura} /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(imagem)} >>\nstream\n".encode() + imagem + b"\nendstream",
        f"<< /Length {len(conteudo)} >>\nstream\n".encode() + conteudo + b"\nendstream",
    ]
    saida, posicoes = bytearray(b"%PDF-1.4\n"), []
    for numero, objeto in enumerate(objetos, 1):
        posicoes.append(len(saida))
        saida += f"{numero} 0 obj\n".encode() + objeto + b"\nendobj\n"
    inicio_xref = len(saida)
    saida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    saida += b"".join(f"{posicao:010d} 00000 n \n".encode() for posicao in posicoes)
    saida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{inicio_xref}\n%%EOF\n".encode()
    caminho = pasta / "scan.pdf"
    caminho.write_bytes(bytes(saida))
    return caminho


@pytest.fixture
def texto_txt(tmp_path):
    caminho = tmp_path / "curriculo.txt"
    caminho.write_text(CURRICULO, encoding="utf-8")
    return caminho


def test_doc_e_lido_pelo_libreoffice(texto_txt, tmp_path):
    doc = _converter(texto_txt, "doc", tmp_path)

    texto = ia_utils.extrair_texto_curriculo(str(doc))

    assert "Operadora de Injetora" in texto
    assert "Arqplast" in texto


def test_pdf_digitalizado_passa_pelo_ocr(texto_txt, tmp_path):
    scan = _pdf_so_imagem(_converter(texto_txt, "pdf", tmp_path), tmp_path, dpi=150)
    assert not "".join(p.extract_text() or "" for p in pypdf.PdfReader(str(scan)).pages).strip()

    texto = ia_utils.extrair_texto_curriculo(str(scan))

    assert "Maria Aparecida Souza" in texto
    assert "Operadora de Injetora" in texto


def test_pdf_com_texto_nao_chama_ocr(texto_txt, tmp_path, monkeypatch):
    pdf = _converter(texto_txt, "pdf", tmp_path)
    monkeypatch.setattr(ia_utils, "_ocr_pdf", lambda caminho: pytest.fail("OCR não deveria rodar"))

    assert "Operadora de Injetora" in ia_utils.extrair_texto_curriculo(str(pdf))


def test_pdf_sem_texto_e_ocr_vazio_mantem_422(texto_txt, tmp_path, monkeypatch):
    scan = _pdf_so_imagem(_converter(texto_txt, "pdf", tmp_path), tmp_path, dpi=50)
    monkeypatch.setattr(ia_utils, "_ocr_pdf", lambda caminho: "")

    with pytest.raises(HTTPException) as erro:
        ia_utils.extrair_texto_curriculo(str(scan))
    assert erro.value.status_code == 422
