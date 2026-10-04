"""Utilitários compartilhados para as integrações de IA (Ollama) deste
projeto — hoje usados pela geração de descrição de vaga com IA ("IAAP", em
routers/perfis_vaga.py) e pela análise de aderência de currículo (em
routers/candidaturas.py). Extraído de perfis_vaga.py quando a segunda feature
foi criada, para não duplicar a lógica de streaming/filtro/log."""

import functools
import glob
import json
import os
import shutil
import subprocess
import tempfile
from typing import Optional

import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from . import config


def filtrar_think_stream(buffer: str, dentro_think: bool):
    """Alguns modelos "thinking" (ex.: qwen3:4b, a variante usada antes da
    troca para qwen3:4b-instruct) devolvem o raciocínio interno dentro de
    <think>...</think> antes da resposta real, mesmo pedindo think:false — o
    qwen3:4b-instruct não faz isso, mas este filtro fica como proteção caso o
    modelo configurado mude no futuro. Processa em streaming, então trata o
    caso da tag chegar dividida entre pedaços (chunks)."""
    TAG_ABRE, TAG_FECHA = "<think>", "</think>"
    if dentro_think:
        fim = buffer.find(TAG_FECHA)
        if fim == -1:
            return "", buffer, True
        return buffer[fim + len(TAG_FECHA):], "", False
    if buffer.startswith(TAG_ABRE):
        return filtrar_think_stream(buffer[len(TAG_ABRE):], True)
    if buffer and TAG_ABRE.startswith(buffer):
        return "", buffer, False  # prefixo parcial de "<think>" — aguarda mais dados
    return buffer, "", False


def gerar_stream_ollama(
    prompt: str,
    num_ctx: int = 2048,
    num_predict: int = 900,
    temperature: float = 0.3,
    log_prefix: str = "ia",
    ao_concluir=None,
) -> StreamingResponse:
    """Abre uma chamada de streaming ao Ollama (/api/chat) e devolve uma
    StreamingResponse de texto puro já filtrando eventuais blocos <think> e
    logando as métricas de performance do Ollama (total/load/eval) quando a
    resposta termina. Erros de conexão/timeout são levantados como
    HTTPException *antes* de abrir o streaming (então viram uma resposta de
    erro JSON normal, não uma resposta truncada no meio).

    `ao_concluir(texto_completo)`, se informado, é chamado depois que todo o
    streaming termina, com o texto completo já filtrado — usado por features
    que precisam salvar o resultado no banco (ex.: análise de aderência de
    currículo). Importante: como a função roda DEPOIS do endpoint retornar a
    StreamingResponse, a sessão de banco injetada por Depends(get_db) já
    pode ter sido fechada — qualquer callback que grave no banco precisa
    abrir sua própria sessão (ver SessionLocal em database.py), não reusar
    a sessão da requisição original."""
    ollama_payload = {
        "model": config.OLLAMA_MODEL,
        "stream": True,
        "keep_alive": "30m",
        "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict},
        "messages": [{"role": "user", "content": prompt}],
    }

    cliente = httpx.Client(timeout=config.OLLAMA_TIMEOUT_SECONDS)
    try:
        requisicao = cliente.build_request("POST", f"{config.OLLAMA_URL}/api/chat", json=ollama_payload)
        resposta = cliente.send(requisicao, stream=True)
        resposta.raise_for_status()
    except httpx.TimeoutException:
        cliente.close()
        raise HTTPException(status_code=504, detail="O serviço de IA demorou demais para responder. Tente novamente.")
    except httpx.HTTPError:
        cliente.close()
        raise HTTPException(status_code=502, detail="Não foi possível se conectar ao serviço de IA no momento.")

    def gerador():
        buffer, dentro_think = "", False
        texto_completo = []
        # Só consideramos o resultado utilizável quando o Ollama confirma o
        # encerramento normal. Se o navegador interromper a conexão (por
        # recarga/navegação) o bloco finally ainda roda, mas não pode gravar
        # o trecho recebido até então como se fosse uma análise completa.
        resposta_concluida = False
        try:
            for linha in resposta.iter_lines():
                if not linha:
                    continue
                dados = json.loads(linha)
                pedaco = (dados.get("message") or {}).get("content", "")
                if pedaco:
                    buffer += pedaco
                    liberado, buffer, dentro_think = filtrar_think_stream(buffer, dentro_think)
                    if liberado:
                        texto_completo.append(liberado)
                        yield liberado
                if dados.get("done"):
                    # "length" significa que o modelo atingiu o limite de
                    # tokens antes de terminar a resposta. Também não é uma
                    # análise completa e, portanto, não deve ser persistida.
                    resposta_concluida = dados.get("done_reason") != "length"
                    print(
                        "[{}] total={}ms load={}ms eval_count={} eval={}ms".format(
                            log_prefix,
                            (dados.get("total_duration") or 0) // 1_000_000,
                            (dados.get("load_duration") or 0) // 1_000_000,
                            dados.get("eval_count"),
                            (dados.get("eval_duration") or 0) // 1_000_000,
                        )
                    )
        finally:
            resposta.close()
            cliente.close()
            if ao_concluir is not None and resposta_concluida and texto_completo:
                try:
                    ao_concluir("".join(texto_completo))
                except Exception as erro:
                    print(f"[{log_prefix}] erro ao salvar resultado (ao_concluir): {erro}")

    return StreamingResponse(gerador(), media_type="text/plain; charset=utf-8")


def gerar_texto_ollama(
    prompt: str,
    num_ctx: int = 4096,
    num_predict: int = 700,
    temperature: float = 0.3,
    log_prefix: str = "ia",
    formato_json: bool = False,
) -> str:
    """Versão síncrona para o trabalhador da fila; só devolve texto quando
    o Ollama confirma término normal, nunca resultado parcial.

    `formato_json` liga a saída JSON nativa do Ollama (format: "json"), que
    restringe a geração a um objeto JSON sintaticamente válido."""
    payload = {"model": config.OLLAMA_MODEL, "stream": True, "keep_alive": "30m", "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict}, "messages": [{"role": "user", "content": prompt}]}
    if formato_json:
        payload["format"] = "json"
    try:
        with httpx.Client(timeout=config.OLLAMA_TIMEOUT_SECONDS) as cliente:
            with cliente.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=payload) as resposta:
                resposta.raise_for_status(); buffer = ""; dentro = False; partes = []; concluida = False
                for linha in resposta.iter_lines():
                    if not linha: continue
                    dados = json.loads(linha); pedaco = (dados.get("message") or {}).get("content", "")
                    if pedaco:
                        buffer += pedaco; liberado, buffer, dentro = filtrar_think_stream(buffer, dentro)
                        if liberado: partes.append(liberado)
                    if dados.get("done"):
                        concluida = dados.get("done_reason") != "length"
                if concluida and partes: return "".join(partes)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="O serviço de IA demorou demais para responder.")
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Não foi possível se conectar ao serviço de IA.")
    raise HTTPException(status_code=502, detail="A IA não concluiu a análise.")


CURRICULO_TEXTO_LIMITE = 6000  # caracteres — evita estourar o contexto do modelo
# Abaixo disso o PDF é tratado como digitalizado: scans às vezes trazem só um
# cabeçalho ou número de página como texto real.
OCR_TEXTO_MINIMO = 50


OCR_MAXIMO_PAGINAS = 6  # currículo escaneado raramente passa disso; limita o tempo do OCR
OCR_TEMPO_LIMITE = 120  # segundos por etapa (rasterização ou OCR de uma página)


def _ocr_pdf(caminho: str) -> str:
    """Mesmo arquivo (caminho, data e tamanho) não passa pelo OCR de novo: a
    indexação, a passagem pela empresa e a aderência leem o mesmo currículo
    logo depois do upload."""
    info = os.stat(caminho)
    return _ocr_pdf_cache(caminho, info.st_mtime_ns, info.st_size)


@functools.lru_cache(maxsize=32)
def _ocr_pdf_cache(caminho: str, _mtime_ns: int, _tamanho: int) -> str:
    """OCR local de um PDF digitalizado: pdftoppm (poppler) rasteriza as
    primeiras páginas a 300 dpi e o Tesseract lê cada uma em português.
    Nada sai do servidor. Sem as ferramentas instaladas devolve vazio e o
    chamador mantém o erro 422 de antes."""
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        print("[ocr] pdftoppm/tesseract não instalados — OCR indisponível")
        return ""
    with tempfile.TemporaryDirectory(prefix="ocr-") as pasta:
        subprocess.run(
            ["pdftoppm", "-r", "300", "-gray", "-png", "-l", str(OCR_MAXIMO_PAGINAS), caminho, os.path.join(pasta, "p")],
            check=True, capture_output=True, timeout=OCR_TEMPO_LIMITE,
        )
        paginas = []
        for imagem in sorted(glob.glob(os.path.join(pasta, "p*.png"))):
            saida = subprocess.run(
                ["tesseract", imagem, "stdout", "-l", "por+eng", "--psm", "3"],
                check=True, capture_output=True, timeout=OCR_TEMPO_LIMITE,
            )
            paginas.append(saida.stdout.decode("utf-8", errors="replace"))
    return "\n".join(paginas)


def _texto_doc(caminho: str) -> str:
    """.doc (Word 97-2003) via LibreOffice headless, convertendo para texto.
    Cada chamada usa um perfil próprio para não esbarrar no bloqueio de
    perfil quando duas conversões rodam ao mesmo tempo."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise HTTPException(
            status_code=415,
            detail="O servidor não tem o LibreOffice instalado para ler currículos .doc — envie em PDF ou DOCX.",
        )
    with tempfile.TemporaryDirectory(prefix="doc-") as pasta:
        subprocess.run(
            [soffice, f"-env:UserInstallation=file://{pasta}/perfil", "--headless",
             "--convert-to", "txt:Text (encoded):UTF8", "--outdir", pasta, caminho],
            check=True, capture_output=True, timeout=OCR_TEMPO_LIMITE,
        )
        saida = os.path.join(pasta, os.path.splitext(os.path.basename(caminho))[0] + ".txt")
        if not os.path.exists(saida):
            return ""
        with open(saida, encoding="utf-8-sig", errors="replace") as arquivo:
            return arquivo.read()


def extrair_texto_curriculo(caminho: str, limite: Optional[int] = CURRICULO_TEXTO_LIMITE) -> str:
    """Extrai o texto de um currículo em PDF, DOCX ou DOC para uso em prompts
    de IA. PDF sem camada de texto (scan ou foto convertida) passa pelo OCR
    local (_ocr_pdf); .doc é convertido pelo LibreOffice (_texto_doc).

    `limite=None` devolve o texto inteiro (índice da busca inteligente, que
    não pode perder as experiências mais antigas no fim do currículo)."""
    extensao = os.path.splitext(caminho)[1].lower()
    if extensao == ".pdf":
        import pypdf

        leitor = pypdf.PdfReader(caminho)
        texto = "\n".join((pagina.extract_text() or "") for pagina in leitor.pages)
        if len(texto.strip()) < OCR_TEXTO_MINIMO:
            try:
                texto_ocr = _ocr_pdf(caminho)
            except (subprocess.SubprocessError, OSError) as erro:
                print(f"[ocr] falha no OCR de {os.path.basename(caminho)}: {erro}")
                texto_ocr = ""
            if len(texto_ocr.strip()) > len(texto.strip()):
                texto = texto_ocr
    elif extensao == ".docx":
        import docx2txt

        texto = docx2txt.process(caminho) or ""
    elif extensao == ".doc":
        try:
            texto = _texto_doc(caminho)
        except (subprocess.SubprocessError, OSError) as erro:
            print(f"[doc] falha ao converter {os.path.basename(caminho)}: {erro}")
            texto = ""
    else:
        raise HTTPException(
            status_code=415,
            detail="Formato não suportado para análise automática — só PDF, DOC e DOCX.",
        )

    texto = texto.strip()
    if not texto:
        raise HTTPException(
            status_code=422,
            detail="Não foi possível extrair texto deste currículo, nem por OCR (imagem ilegível, arquivo protegido ou corrompido).",
        )
    return texto if limite is None else texto[:limite]
