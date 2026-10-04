"""Utilitários compartilhados para as integrações de IA (Ollama) deste
projeto — hoje usados pela geração de descrição de vaga com IA ("IAAP", em
routers/perfis_vaga.py) e pela análise de aderência de currículo (em
routers/candidaturas.py). Extraído de perfis_vaga.py quando a segunda feature
foi criada, para não duplicar a lógica de streaming/filtro/log."""

import json
import os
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


def extrair_texto_curriculo(caminho: str, limite: Optional[int] = CURRICULO_TEXTO_LIMITE) -> str:
    """Extrai o texto de um currículo em PDF ou DOCX para uso em prompts de
    IA. .doc (formato binário legado) não é suportado — exigiria ferramentas
    externas pesadas (LibreOffice/antiword) que não fazem sentido só para
    esta função opcional; o download do arquivo continua funcionando
    normalmente nesse caso, só a análise por IA fica indisponível.

    `limite=None` devolve o texto inteiro (índice da busca inteligente, que
    não pode perder as experiências mais antigas no fim do currículo)."""
    extensao = os.path.splitext(caminho)[1].lower()
    if extensao == ".pdf":
        import pypdf

        leitor = pypdf.PdfReader(caminho)
        texto = "\n".join((pagina.extract_text() or "") for pagina in leitor.pages)
    elif extensao == ".docx":
        import docx2txt

        texto = docx2txt.process(caminho) or ""
    else:
        raise HTTPException(
            status_code=415,
            detail="Não é possível analisar automaticamente currículos em formato .doc — só PDF e DOCX são suportados para essa função.",
        )

    texto = texto.strip()
    if not texto:
        raise HTTPException(
            status_code=422,
            detail="Não foi possível extrair texto deste currículo (pode ser uma imagem digitalizada, sem texto real).",
        )
    return texto if limite is None else texto[:limite]
