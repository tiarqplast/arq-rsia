"""Gateway central da IAAP para seleção, fallback e rastreabilidade de LLMs.

As funcionalidades conhecem apenas o contrato da tarefa; detalhes de Ollama
ou de uma API OpenAI-compatible ficam isolados aqui.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Optional

import httpx
from fastapi import Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from . import config
from .database import get_db
from .ia_utils import gerar_texto_ollama

# "automatico" = IAAP local e, se falhar, o secundário; "secundario_local" é
# a sequência inversa.
MODOS_LLM = {"automatico", "local", "secundario", "secundario_local"}
MODOS_COM_SECUNDARIO = {"secundario", "secundario_local"}
MARCADOR_ERRO_STREAM = "__IAAP_ERRO__::"
# Chave em configuracoes_sistema com o modo escolhido pelo admin; vale para
# todos os usuários. Sem registro, vale LLM_DEFAULT_MODE do .env.
CHAVE_MODO_LLM = "ia.modo_llm"
# Modo de uma tarefa específica (Configurações › IAAP): "ia.modo_tarefa.<chave>".
# Sem registro, ou com "padrao", a tarefa segue o modo geral.
PREFIXO_MODO_TAREFA = "ia.modo_tarefa."
MODO_PADRAO_TAREFA = "padrao"

# Tarefas que chamam a IAAP. A chave é o nome registrado em execucoes_llm sem
# o sufixo de versão (".v1", ".v2"), para a configuração sobreviver a uma
# mudança de prompt.
TAREFAS_IAAP = {
    "candidaturas.aderencia": {
        "nome": "Análise de aderência",
        "grupo": "Processo seletivo",
        "descricao": "Compara o currículo com os requisitos da vaga no Pipeline e dá as notas por critério.",
    },
    "candidatos.sugestoes-vagas": {
        "nome": "Sugestão de vagas compatíveis",
        "grupo": "Processo seletivo",
        "descricao": "Avalia o candidato contra as vagas publicadas, na importação e no Banco de Talentos.",
    },
    "perfis_vaga.gerar-descricao": {
        "nome": "Descrição de cargo",
        "grupo": "Processo seletivo",
        "descricao": "Botão \"Sugerir com IAAP\" do Perfil de Vaga.",
    },
    "candidatos.importar-curriculo": {
        "nome": "Importação de currículo",
        "grupo": "Banco de Talentos",
        "descricao": "Lê o currículo enviado no painel e preenche o cadastro do candidato.",
    },
    "candidatos.importar-curriculo-email": {
        "nome": "Importação de currículo por e-mail",
        "grupo": "Banco de Talentos",
        "descricao": "Lê os currículos da caixa de e-mail e preenche o cadastro, sem ninguém esperando na tela.",
    },
    "candidatos.experiencias": {
        "nome": "Índice da busca inteligente",
        "grupo": "Banco de Talentos",
        "descricao": "Extrai as experiências profissionais de cada currículo para a busca por empresa e cargo.",
    },
    "candidatos.passagem-empresa": {
        "nome": "Verificação de passagem pela empresa",
        "grupo": "Banco de Talentos",
        "descricao": "Confere se o candidato já trabalhou na Arqplast.",
    },
    "banco.busca.interpretar": {
        "nome": "Interpretação da busca",
        "grupo": "Banco de Talentos",
        "descricao": "Converte a frase da busca inteligente em filtros.",
    },
}


@dataclass
class ResultadoLLM:
    texto: str
    modo_solicitado: str
    provedor_usado: str
    modelo_usado: str
    fallback_utilizado: bool
    duracao_ms: int


def normalizar_modo_llm(modo: Optional[str]) -> str:
    valor = (modo or config.LLM_DEFAULT_MODE).strip().lower()
    if valor not in MODOS_LLM:
        raise HTTPException(status_code=400, detail="Modo de IA inválido.")
    if valor in MODOS_COM_SECUNDARIO and not config.LLM_SECONDARY_CONFIGURED:
        raise HTTPException(status_code=503, detail="O modelo secundário ainda não foi configurado.")
    return valor


def _modo_utilizavel(valor: Optional[str]) -> bool:
    return valor in MODOS_LLM and (valor not in MODOS_COM_SECUNDARIO or config.LLM_SECONDARY_CONFIGURED)


def modo_llm_global(db: Session) -> str:
    """Modo escolhido pelo admin para todo o sistema. Se o secundário deixou de
    estar configurado depois da escolha, volta ao automático em vez de falhar
    todas as análises."""
    from .models import ConfiguracaoSistema

    registro = db.get(ConfiguracaoSistema, CHAVE_MODO_LLM)
    valor = (registro.valor if registro else config.LLM_DEFAULT_MODE).strip().lower()
    return valor if _modo_utilizavel(valor) else "automatico"


def modo_configurado_tarefa(db: Session, tarefa: str) -> str:
    """O que o admin escolheu para a tarefa ("padrao" se nada)."""
    from .models import ConfiguracaoSistema

    registro = db.get(ConfiguracaoSistema, PREFIXO_MODO_TAREFA + tarefa)
    valor = (registro.valor if registro else MODO_PADRAO_TAREFA).strip().lower()
    return valor if valor == MODO_PADRAO_TAREFA or valor in MODOS_LLM else MODO_PADRAO_TAREFA


def modo_llm_tarefa(db: Session, tarefa: str) -> str:
    """Modo efetivo de uma tarefa: o escolhido para ela ou, se for "padrao" ou
    depender de um secundário que deixou de estar configurado, o modo geral."""
    if tarefa not in TAREFAS_IAAP:
        raise ValueError(f"Tarefa da IAAP desconhecida: {tarefa}")
    valor = modo_configurado_tarefa(db, tarefa)
    return valor if valor != MODO_PADRAO_TAREFA and _modo_utilizavel(valor) else modo_llm_global(db)


def modo_da_tarefa(tarefa: str) -> Callable[..., str]:
    """Dependência das rotas que chamam a IAAP. Não aceita escolha do
    navegador (o antigo cabeçalho X-LLM-Mode é ignorado): vale o modo que o
    admin definiu para a tarefa ou, sem isso, o modo geral."""
    if tarefa not in TAREFAS_IAAP:
        raise ValueError(f"Tarefa da IAAP desconhecida: {tarefa}")

    def _obter(db: Session = Depends(get_db)) -> str:
        return modo_llm_tarefa(db, tarefa)

    return _obter


def configuracao_publica(db: Session) -> dict:
    return {
        "modo_atual": modo_llm_global(db),
        "modo_padrao": config.LLM_DEFAULT_MODE,
        "secundario_configurado": config.LLM_SECONDARY_CONFIGURED,
        "modelo_local": config.OLLAMA_MODEL,
        "nome_secundario": config.LLM_SECONDARY_NAME,
        "modelo_secundario": config.LLM_SECONDARY_MODEL if config.LLM_SECONDARY_CONFIGURED else None,
    }


def _endpoint_secundario() -> str:
    if config.LLM_SECONDARY_URL.endswith("/chat/completions"):
        return config.LLM_SECONDARY_URL
    return config.LLM_SECONDARY_URL + "/chat/completions"


def _gerar_texto_secundario(
    prompt: str,
    num_predict: int,
    temperature: float,
    formato_json: bool = False,
) -> str:
    headers = {"Content-Type": "application/json"}
    if config.LLM_SECONDARY_API_KEY:
        headers["Authorization"] = "Bearer " + config.LLM_SECONDARY_API_KEY
    payload = {
        "model": config.LLM_SECONDARY_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        # Modelos com raciocínio interno (como Gemini 2.5) contabilizam esse
        # processamento no limite de saída. Um piso configurável evita que o
        # conteúdo visível seja cortado antes de cumprir o contrato da tarefa.
        "max_tokens": max(num_predict, config.LLM_SECONDARY_MIN_OUTPUT_TOKENS),
        "stream": False,
    }
    if config.LLM_SECONDARY_REASONING_EFFORT:
        payload["reasoning_effort"] = config.LLM_SECONDARY_REASONING_EFFORT
    if formato_json:
        payload["response_format"] = {"type": "json_object"}
    try:
        with httpx.Client(timeout=config.LLM_SECONDARY_TIMEOUT_SECONDS) as cliente:
            resposta = cliente.post(_endpoint_secundario(), headers=headers, json=payload)
            resposta.raise_for_status()
            dados = resposta.json()
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="O modelo secundário demorou demais para responder.")
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=502, detail="Não foi possível obter resposta do modelo secundário.")
    try:
        escolha = dados["choices"][0]
        texto = (escolha["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(status_code=502, detail="O modelo secundário devolveu uma resposta inválida.")
    if escolha.get("finish_reason") == "length":
        # Sem isto, o JSON cortado falhava mais adiante com um confuso
        # "Expecting ',' delimiter".
        raise HTTPException(
            status_code=502,
            detail="A resposta do modelo secundário foi cortada pelo limite de tokens. "
                   "Tente novamente; se persistir, revise LLM_SECONDARY_MIN_OUTPUT_TOKENS e "
                   "LLM_SECONDARY_REASONING_EFFORT no .env.",
        )
    if not texto:
        raise HTTPException(status_code=502, detail="O modelo secundário devolveu uma resposta vazia.")
    return texto


def _registrar_execucao(resultado: Optional[ResultadoLLM], tarefa: str, modo: str, erro: Optional[str], duracao_ms: int) -> None:
    # As fixtures usam bancos isolados; não permita que um log técnico abra a
    # SessionLocal global durante testes.
    if config.TESTING:
        return
    db = None
    try:
        from .database import SessionLocal
        from .models import ExecucaoLLM

        db = SessionLocal()
        db.add(ExecucaoLLM(
            tarefa=tarefa,
            modo_solicitado=modo,
            provedor_usado=resultado.provedor_usado if resultado else None,
            modelo_usado=resultado.modelo_usado if resultado else None,
            fallback_utilizado=resultado.fallback_utilizado if resultado else False,
            sucesso=resultado is not None,
            erro=erro,
            duracao_ms=duracao_ms,
        ))
        db.commit()
    except Exception as falha_log:
        print(f"[llm-gateway] falha ao registrar execução: {falha_log}")
    finally:
        if db is not None:
            db.close()


def _gerar_no_provedor(
    provedor: str,
    prompt: str,
    num_ctx: int,
    num_predict: int,
    temperature: float,
    tarefa: str,
    json_estruturado: bool,
) -> tuple[str, str]:
    if provedor == "local":
        texto = gerar_texto_ollama(
            prompt,
            num_ctx=num_ctx,
            num_predict=num_predict,
            temperature=temperature,
            log_prefix=tarefa,
            formato_json=json_estruturado,
        )
        return texto, config.OLLAMA_MODEL
    texto = _gerar_texto_secundario(
        prompt, num_predict=num_predict, temperature=temperature, formato_json=json_estruturado,
    )
    return texto, config.LLM_SECONDARY_MODEL


def _gerar_e_validar(
    provedor: str,
    prompt: str,
    num_ctx: int,
    num_predict: int,
    temperature: float,
    tarefa: str,
    validar: Optional[Callable[[str], object]],
    json_estruturado: bool,
) -> tuple[str, str]:
    """Uma resposta que chega inteira mas viola o contrato (ex.: "Expecting
    ',' delimiter") ganha uma segunda chance no mesmo provedor, com
    temperatura 0, antes de passar ao próximo. Falhas de transporte, tempo
    esgotado e resposta cortada (HTTPException) não se repetem: ou não
    mudariam, ou já cabem ao fallback. Com temperatura já em 0 a nova
    tentativa repetiria a mesma resposta, então não é feita."""
    texto, modelo = _gerar_no_provedor(provedor, prompt, num_ctx, num_predict, temperature, tarefa, json_estruturado)
    if validar is None:
        return texto, modelo
    try:
        validar(texto)
        return texto, modelo
    except HTTPException:
        raise
    except Exception as erro:
        if temperature <= 0:
            raise
        print(f"[{tarefa}] provedor {provedor} violou o contrato ({erro}); nova tentativa com temperatura 0")
    texto, modelo = _gerar_no_provedor(provedor, prompt, num_ctx, num_predict, 0.0, tarefa, json_estruturado)
    validar(texto)
    return texto, modelo


def gerar_texto_llm(
    prompt: str,
    modo: Optional[str] = None,
    num_ctx: int = 4096,
    num_predict: int = 700,
    temperature: float = 0.3,
    tarefa: str = "iaap",
    validar: Optional[Callable[[str], object]] = None,
    json_estruturado: bool = False,
) -> ResultadoLLM:
    """`json_estruturado` pede saída JSON nativa ao provedor (format: "json"
    no Ollama, response_format json_object na API OpenAI-compatible). Ambos
    só produzem um objeto na raiz: tarefas cujo contrato é uma lista JSON
    não podem ligá-lo."""
    modo_normalizado = normalizar_modo_llm(modo)
    if modo_normalizado == "local":
        provedores = ["local"]
    elif modo_normalizado == "secundario":
        provedores = ["secundario"]
    elif modo_normalizado == "secundario_local":
        provedores = ["secundario", "local"]
    else:
        provedores = ["local"] + (["secundario"] if config.LLM_SECONDARY_CONFIGURED else [])

    inicio = time.monotonic()
    ultimo_erro: Exception | None = None
    for indice, provedor in enumerate(provedores):
        try:
            texto, modelo = _gerar_e_validar(
                provedor, prompt, num_ctx, num_predict, temperature, tarefa, validar, json_estruturado,
            )
            duracao = int((time.monotonic() - inicio) * 1000)
            resultado = ResultadoLLM(
                texto=texto,
                modo_solicitado=modo_normalizado,
                provedor_usado=provedor,
                modelo_usado=modelo,
                fallback_utilizado=indice > 0,
                duracao_ms=duracao,
            )
            _registrar_execucao(resultado, tarefa, modo_normalizado, None, duracao)
            return resultado
        except Exception as erro:
            ultimo_erro = erro
            print(f"[{tarefa}] provedor {provedor} falhou: {getattr(erro, 'detail', erro)}")

    duracao = int((time.monotonic() - inicio) * 1000)
    detalhe = str(getattr(ultimo_erro, "detail", ultimo_erro or "A IA não concluiu a solicitação."))
    _registrar_execucao(None, tarefa, modo_normalizado, detalhe, duracao)
    codigo = getattr(ultimo_erro, "status_code", 502)
    raise HTTPException(status_code=codigo, detail=detalhe)


def gerar_stream_llm(
    prompt: str,
    modo: Optional[str] = None,
    num_ctx: int = 4096,
    num_predict: int = 700,
    temperature: float = 0.3,
    tarefa: str = "iaap",
    validar: Optional[Callable[[str], object]] = None,
    json_estruturado: bool = False,
    ao_concluir: Optional[Callable[[str], None]] = None,
    ao_metadata: Optional[Callable[[ResultadoLLM], None]] = None,
) -> StreamingResponse:
    modo_normalizado = normalizar_modo_llm(modo)

    def gerador():
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm-gateway") as executor:
            futuro = executor.submit(
                gerar_texto_llm,
                prompt,
                modo_normalizado,
                num_ctx,
                num_predict,
                temperature,
                tarefa,
                validar,
                json_estruturado,
            )
            # Espaços são neutros para texto e JSON, e mantêm vivo o proxy
            # enquanto aguardamos uma resposta completa e validada.
            while not futuro.done():
                yield " "
                time.sleep(2)
            try:
                resultado = futuro.result()
                if ao_concluir is not None:
                    ao_concluir(resultado.texto)
                if ao_metadata is not None:
                    ao_metadata(resultado)
                yield resultado.texto
            except Exception as erro:
                yield MARCADOR_ERRO_STREAM + str(getattr(erro, "detail", erro))

    return StreamingResponse(gerador(), media_type="text/plain; charset=utf-8")
