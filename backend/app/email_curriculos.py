"""Importação automática de currículos recebidos por e-mail.

O admin cadastra em Configurações uma caixa do Microsoft 365 (ex.: a de
seleção) e uma pasta dela. A cada `intervalo_min` (timer systemd
`deploy/arq-rsia-email-curriculos.timer`, ou o botão "Processar agora"), cada
anexo PDF/DOCX das mensagens dessa pasta passa pelo mesmo fluxo da
importação manual do painel (routers/candidatos.py): a IAAP extrai o
cadastro, os dados são normalizados, o candidato é criado e recebe a
verificação de passagem pela empresa, o índice da busca inteligente e as
sugestões de vagas. A diferença é que não há revisão humana antes: o
candidato entra com `revisao_pendente` para o recrutador conferir depois.

- E-mail ou CPF já cadastrado: só o arquivo do currículo é trocado (o
  cadastro já revisado não muda) e o índice é refeito.
- A mensagem vai para a subpasta "Processados" ou "Com erro" da pasta de
  entrada. Falha da IAAP é tratada como temporária: a mensagem fica e é
  tentada de novo nas próximas rodadas, até MAXIMO_TENTATIVAS.
- Cada anexo vira um registro em `email_importacoes` (histórico e
  idempotência pelo Internet-Message-ID, que não muda quando a mensagem é
  movida).

Requer a permissão de aplicação Mail.ReadWrite no App Registration GRAPH_*,
restrita à caixa de seleção por uma Application Access Policy do Exchange.
"""
import base64
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session

from . import config, graph
from .alertas import TIPO_CAIXA_EMAIL_FALHA, TIPO_EMAIL_CURRICULO_ERRO, criar_alerta, resolver_automaticamente
from .auditoria import registrar_auditoria
from .dados_candidato import DadoInvalido, normalizar_dados_pessoais
from .database import SessionLocal
from .ia_utils import extrair_texto_curriculo
from .llm_gateway import gerar_texto_llm, modo_llm_tarefa, tarefa_versionada
from .models import Candidato, ConfiguracaoSistema, EmailImportacao
from .passagem_empresa import atualizar_passagem_empresa
from .perfil_profissional import indexar_candidato
from .routers import candidatos as rotas_candidatos

CHAVE_CONFIG = "email_curriculos.config"
CHAVE_ULTIMA_EXECUCAO = "email_curriculos.ultima_execucao"
CHAVE_ULTIMO_RESULTADO = "email_curriculos.ultimo_resultado"
INTERVALOS_PERMITIDOS = (5, 15, 30, 60)
CONFIG_PADRAO = {"habilitado": False, "caixa": "", "pasta": "", "intervalo_min": 15}
PASTA_PROCESSADOS = "Processados"
PASTA_ERROS = "Com erro"
EXTENSOES = {".pdf", ".doc", ".docx"}
MAXIMO_TENTATIVAS = 3
MENSAGENS_POR_RODADA = 50
AUTOR = "IAAP (e-mail)"
ARQUIVO_TRAVA = os.path.join(os.path.dirname(config.CURRICULOS_DIR), "email_curriculos.lock")


class ErroDefinitivo(Exception):
    """O anexo não pode ser importado (formato, tamanho, sem texto, sem
    e-mail…): registrado como erro, sem nova tentativa."""


class ErroTemporario(Exception):
    """Falha que pode passar sozinha (IAAP fora do ar): tentar de novo."""


# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

def _ler_json(db: Session, chave: str, padrao):
    registro = db.get(ConfiguracaoSistema, chave)
    if not registro:
        return padrao
    try:
        return json.loads(registro.valor)
    except (TypeError, ValueError):
        return padrao


def _gravar(db: Session, chave: str, valor: str, autor: Optional[str]) -> None:
    registro = db.get(ConfiguracaoSistema, chave)
    if registro:
        registro.valor = valor
        registro.atualizado_por = autor
    else:
        db.add(ConfiguracaoSistema(chave=chave, valor=valor, atualizado_por=autor))


def obter_config(db: Session) -> dict:
    dados = _ler_json(db, CHAVE_CONFIG, {})
    resultado = dict(CONFIG_PADRAO)
    if isinstance(dados, dict):
        resultado.update({chave: dados[chave] for chave in CONFIG_PADRAO if chave in dados})
    return resultado


def validar_config(habilitado: bool, caixa: str, pasta: str, intervalo_min: int) -> dict:
    """Levanta ValueError com mensagem pronta para o usuário."""
    caixa = (caixa or "").strip().lower()
    pasta = (pasta or "").strip().strip("/")
    if caixa:
        try:
            caixa = validate_email(caixa, check_deliverability=False).normalized.lower()
        except EmailNotValidError as erro:
            raise ValueError(f'E-mail da caixa inválido: "{caixa}".') from erro
        dominio = caixa.rsplit("@", 1)[1]
        if config.OUTLOOK_DOMINIOS_PERMITIDOS and dominio not in config.OUTLOOK_DOMINIOS_PERMITIDOS:
            raise ValueError("A caixa precisa ser do domínio da empresa (" + ", ".join(
                "@" + d for d in config.OUTLOOK_DOMINIOS_PERMITIDOS) + ").")
    if intervalo_min not in INTERVALOS_PERMITIDOS:
        raise ValueError("Intervalo inválido.")
    if habilitado and (not caixa or not pasta):
        raise ValueError("Informe a caixa de e-mail e a pasta antes de habilitar.")
    return {"habilitado": bool(habilitado), "caixa": caixa, "pasta": pasta, "intervalo_min": intervalo_min}


def salvar_config(db: Session, dados: dict, autor: str) -> None:
    _gravar(db, CHAVE_CONFIG, json.dumps(dados, ensure_ascii=False), autor)


def ultima_execucao(db: Session) -> Optional[datetime]:
    registro = db.get(ConfiguracaoSistema, CHAVE_ULTIMA_EXECUCAO)
    try:
        return datetime.fromisoformat(registro.valor) if registro else None
    except ValueError:
        return None


def ultimo_resultado(db: Session) -> Optional[dict]:
    resultado = _ler_json(db, CHAVE_ULTIMO_RESULTADO, None)
    return resultado if isinstance(resultado, dict) else None


# ---------------------------------------------------------------------------
# Microsoft Graph (caixa de e-mail)
# ---------------------------------------------------------------------------

def _mensagem_erro_graph(status: int, corpo: str) -> str:
    codigo, mensagem = graph.codigo_e_mensagem(corpo)
    if status in {401, 403}:
        return (
            "Sem permissão para ler a caixa no Microsoft Graph — verifique se o aplicativo tem Mail.ReadWrite "
            f"(aplicação) com consentimento de admin e acesso a esta caixa. ({codigo})"
        )
    if status == 404 and codigo in {"ErrorInvalidUser", "MailboxNotEnabledForRESTAPI", "ResourceNotFound"}:
        return f"A caixa de e-mail não foi encontrada no Microsoft 365. ({codigo})"
    return f"Microsoft Graph retornou erro {status}: {codigo} {mensagem}".strip()


def _graph(metodo: str, caminho: str, corpo: dict | None = None, params: dict | None = None) -> dict | None:
    return graph.requisicao(metodo, caminho, corpo, params=params, traduzir_erro=_mensagem_erro_graph)


def _escapar_odata(texto: str) -> str:
    return texto.replace("'", "''")


def graph_pasta_filha(caixa: str, pai: str, nome: str, criar: bool = False) -> Optional[str]:
    """Id da subpasta `nome` de `pai` (id ou nome conhecido, ex.: "msgfolderroot")."""
    resposta = _graph(
        "GET", f"/users/{caixa}/mailFolders/{pai}/childFolders",
        params={"$filter": f"displayName eq '{_escapar_odata(nome)}'", "$select": "id,displayName",
                "includeHiddenFolders": "true"},
    ) or {}
    for pasta in resposta.get("value", []):
        return pasta["id"]
    if not criar:
        return None
    try:
        return (_graph("POST", f"/users/{caixa}/mailFolders/{pai}/childFolders", {"displayName": nome}) or {})["id"]
    except graph.GraphError as erro:
        if erro.status == 409:  # criada por outra execução entre a busca e a criação
            return graph_pasta_filha(caixa, pai, nome)
        raise


def graph_localizar_pasta(caixa: str, caminho: str) -> Optional[str]:
    """Aceita "Currículos" (na raiz da caixa ou dentro da Caixa de Entrada) ou
    "Caixa de Entrada/Currículos" ("Inbox" e "Caixa de Entrada" apontam para
    a caixa de entrada)."""
    partes = [p.strip() for p in caminho.split("/") if p.strip()]
    if len(partes) == 1 and partes[0].lower() not in {"inbox", "caixa de entrada"}:
        # Nome simples: o usuário costuma criar a pasta dentro da Caixa de Entrada.
        return graph_pasta_filha(caixa, "msgfolderroot", partes[0]) or graph_pasta_filha(caixa, "inbox", partes[0])
    atual = "msgfolderroot"
    for indice, parte in enumerate(p.strip() for p in caminho.split("/") if p.strip()):
        if indice == 0 and parte.lower() in {"inbox", "caixa de entrada"}:
            atual = "inbox"
            continue
        atual = graph_pasta_filha(caixa, atual, parte)
        if not atual:
            return None
    return None if atual == "msgfolderroot" else atual


def graph_listar_mensagens(caixa: str, pasta_id: str) -> list[dict]:
    resposta = _graph(
        "GET", f"/users/{caixa}/mailFolders/{pasta_id}/messages",
        params={"$select": "id,internetMessageId,subject,from,receivedDateTime,hasAttachments",
                "$orderby": "receivedDateTime asc", "$top": str(MENSAGENS_POR_RODADA)},
    ) or {}
    return resposta.get("value", [])


def graph_listar_anexos(caixa: str, mensagem_id: str) -> list[dict]:
    resposta = _graph("GET", f"/users/{caixa}/messages/{mensagem_id}/attachments") or {}
    return [
        anexo for anexo in resposta.get("value", [])
        if anexo.get("@odata.type") == "#microsoft.graph.fileAttachment" and not anexo.get("isInline")
    ]


def graph_mover_mensagem(caixa: str, mensagem_id: str, pasta_id: str) -> None:
    _graph("POST", f"/users/{caixa}/messages/{mensagem_id}/move", {"destinationId": pasta_id})


def testar_conexao(caixa: str, pasta: str) -> str:
    """Mensagem de sucesso; levanta ValueError/GraphError com o motivo."""
    if not graph.credenciais_configuradas():
        raise ValueError("As credenciais GRAPH_* não estão configuradas no servidor.")
    pasta_id = graph_localizar_pasta(caixa, pasta)
    if not pasta_id:
        raise ValueError(f'A pasta "{pasta}" não foi encontrada na caixa {caixa}.')
    quantidade = len(graph_listar_mensagens(caixa, pasta_id))
    texto = f"{quantidade} mensagem" if quantidade == 1 else f"{quantidade} mensagens"
    if quantidade == MENSAGENS_POR_RODADA:
        texto = f"{MENSAGENS_POR_RODADA} mensagens ou mais"
    return f'Conexão ok: pasta "{pasta}" encontrada com {texto} aguardando processamento.'


# ---------------------------------------------------------------------------
# Importação de um anexo — mesmo fluxo da importação manual
# ---------------------------------------------------------------------------

def _texto_do_anexo(conteudo: bytes, extensao: str) -> str:
    caminho = None
    try:
        with tempfile.NamedTemporaryFile(suffix=extensao, delete=False) as temporario:
            temporario.write(conteudo)
            caminho = temporario.name
        return extrair_texto_curriculo(caminho)
    except Exception as erro:
        raise ErroDefinitivo(
            "Não foi possível ler o texto do currículo, nem por OCR (arquivo protegido, corrompido ou imagem ilegível)."
        ) from erro
    finally:
        if caminho and os.path.exists(caminho):
            os.remove(caminho)


def _cadastro_pela_iaap(texto: str, modo: str) -> dict:
    try:
        resultado = gerar_texto_llm(
            rotas_candidatos.prompt_extracao_cadastro(texto),
            modo=modo,
            num_ctx=4096,
            num_predict=650,
            temperature=0.1,
            tarefa=tarefa_versionada("candidatos.importar-curriculo-email"),
            validar=rotas_candidatos._validar_json_cadastro_iaap,
            json_estruturado=True,
        )
    except Exception as erro:
        raise ErroTemporario(f"A IAAP não respondeu: {getattr(erro, 'detail', erro)}") from erro
    limpo = resultado.texto.strip().replace("```json", "").replace("```", "").strip()
    return json.loads(limpo[limpo.find("{"): limpo.rfind("}") + 1])


def _email_valido(valor: Optional[str]) -> Optional[str]:
    try:
        return validate_email((valor or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def _email_do_candidato(dados: dict, remetente: Optional[str]) -> str:
    """O do currículo; sem ele, o remetente — a não ser que seja um endereço
    interno (currículo encaminhado pelo RH, o e-mail seria do recrutador)."""
    email = _email_valido(dados.get("email"))
    if email:
        return email
    remetente = _email_valido(remetente)
    if remetente and remetente.rsplit("@", 1)[1] not in config.OUTLOOK_DOMINIOS_PERMITIDOS:
        return remetente
    raise ErroDefinitivo("O currículo não traz e-mail do candidato e a mensagem veio de um endereço interno.")


def _dados_pessoais_tolerantes(dados: dict) -> dict:
    """Como na importação manual, mas um valor fora do padrão vira vazio em
    vez de impedir a importação (não há ninguém para corrigir na hora)."""
    resultado = {}
    for campo in ("genero", "nascimento", "estado_civil", "pcd", "possui_filhos"):
        try:
            resultado[campo] = normalizar_dados_pessoais({campo: dados.get(campo)})[campo]
        except DadoInvalido:
            resultado[campo] = None
    return resultado


def _campos_do_cadastro(dados: dict, email: str) -> dict:
    nome = rotas_candidatos._normalizar_nome(str(dados.get("nome") or ""))
    if not nome:
        raise ErroDefinitivo("A IAAP não identificou o nome do candidato no currículo.")
    campos = {chave: str(dados.get(chave) or "").strip() or None for chave in (
        "cpf", "pais", "telefone", "cep", "estado", "cidade", "formacao", "ultimo_cargo",
        "pretensao_salarial", "ultima_empresa", "ultimo_salario",
    )}
    campos.update(_dados_pessoais_tolerantes(dados))
    campos.update(nome=nome, email=email, cargos_aderentes=dados.get("cargos_aderentes") or [])
    return campos


def _gerar_sugestoes_vagas(candidato_id: int, modo: str) -> None:
    """Igual ao passo "Vagas sugeridas" que o painel roda depois da
    importação manual; falha aqui não desfaz a importação."""
    sessao = SessionLocal()
    try:
        candidato = sessao.get(Candidato, candidato_id)
        prompt, vagas_permitidas = rotas_candidatos.preparar_sugestoes_vagas(sessao, candidato)
        if prompt is None:
            return
        registrar_auditoria(
            sessao,
            "solicitou triagem IAAP",
            "candidato",
            candidato.id,
            f'Solicitou automaticamente a triagem IAAP de "{candidato.nome}" em {len(vagas_permitidas)} vaga(s).',
            AUTOR,
        )
        sessao.commit()
        resultado = gerar_texto_llm(
            prompt, modo=modo, num_ctx=16384, num_predict=2200, temperature=0.1,
            tarefa=tarefa_versionada("candidatos.sugestoes-vagas"), validar=rotas_candidatos._extrair_lista_sugestoes_iaap,
        )
        rotas_candidatos._persistir_sugestoes_iaap(
            candidato_id, vagas_permitidas, resultado.texto, AUTOR,
        )
    except Exception as erro:
        try:
            rotas_candidatos._registrar_falha_sugestoes_iaap(candidato_id, AUTOR, erro)
        except Exception as erro_auditoria:
            print(f"[email-curriculos] candidato {candidato_id}: falha não registrada na auditoria ({erro_auditoria})")
        print(f"[email-curriculos] candidato {candidato_id}: sugestões de vagas não geradas ({getattr(erro, 'detail', erro)})")
    finally:
        sessao.close()


def _substituir_curriculo(sessao: Session, candidato: Candidato, conteudo: bytes, extensao: str,
                          nome_original: str, origem_email: str) -> None:
    pasta = rotas_candidatos.CURRICULOS_DIR
    os.makedirs(pasta, exist_ok=True)
    nome_salvo = f"{os.urandom(16).hex()}{extensao}"
    with open(os.path.join(pasta, nome_salvo), "wb") as destino:
        destino.write(conteudo)
    antigo = candidato.curriculo_arquivo
    candidato.curriculo_arquivo = nome_salvo
    candidato.curriculo_nome_original = nome_original
    candidato.passagem_empresa = None
    candidato.passagem_empresa_trecho = None
    registrar_auditoria(
        sessao, "atualizou currículo por e-mail", "candidato", candidato.id,
        f'Substituiu o currículo de "{candidato.nome}" pelo recebido em {origem_email}.', AUTOR,
    )
    sessao.commit()
    if antigo and os.path.exists(os.path.join(pasta, antigo)):
        os.remove(os.path.join(pasta, antigo))


def importar_anexo(sessao: Session, conteudo: bytes, nome_original: str, remetente: Optional[str],
                   origem_email: str) -> tuple[str, int]:
    """Devolve (status, candidato_id). Levanta ErroDefinitivo/ErroTemporario."""
    extensao = os.path.splitext(nome_original)[1].lower()
    if extensao not in EXTENSOES:
        raise ErroDefinitivo("Formato não aceito — só PDF, DOC ou DOCX.")
    if not conteudo:
        raise ErroDefinitivo("O anexo está vazio.")
    if len(conteudo) > config.CURRICULO_TAMANHO_MAXIMO:
        raise ErroDefinitivo("O currículo tem mais de 5 MB.")
    texto = _texto_do_anexo(conteudo, extensao)
    dados = _cadastro_pela_iaap(texto, modo_llm_tarefa(sessao, "candidatos.importar-curriculo-email"))
    email = _email_do_candidato(dados, remetente)
    campos = _campos_do_cadastro(dados, email)

    existente = rotas_candidatos.buscar_candidato_existente(sessao, email, campos.get("cpf"))
    if existente:
        _substituir_curriculo(sessao, existente, conteudo, extensao, nome_original, origem_email)
        candidato_id, status = existente.id, "atualizado"
    else:
        candidato = rotas_candidatos.criar_candidato_importado(
            sessao, campos, conteudo, extensao, nome_original, AUTOR,
            f'Importou o currículo de "{campos["nome"]}" recebido em {origem_email}.',
            origem="email", revisao_pendente=True,
        )
        candidato_id, status = candidato.id, "importado"

    # Mesmos passos que a importação manual agenda em segundo plano; aqui já
    # estamos fora da requisição, então rodam em sequência.
    atualizar_passagem_empresa(candidato_id)
    indexar_candidato(candidato_id)
    if status == "importado":
        _gerar_sugestoes_vagas(candidato_id, modo_llm_tarefa(sessao, "candidatos.sugestoes-vagas"))
    return status, candidato_id


# ---------------------------------------------------------------------------
# Rodada
# ---------------------------------------------------------------------------

@contextmanager
def _trava():
    """Impede duas rodadas ao mesmo tempo (timer + "Processar agora")."""
    os.makedirs(os.path.dirname(ARQUIVO_TRAVA), exist_ok=True)
    with open(ARQUIVO_TRAVA, "w") as arquivo:
        try:
            fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(arquivo, fcntl.LOCK_UN)


def _registro(sessao: Session, message_id: str, anexo_nome: str) -> Optional[EmailImportacao]:
    return sessao.query(EmailImportacao).filter(
        EmailImportacao.message_id == message_id, EmailImportacao.anexo_nome == anexo_nome,
    ).first()


def _registrar(sessao: Session, mensagem: dict, anexo_nome: str, status: str,
               candidato_id: Optional[int] = None, erro: Optional[str] = None) -> EmailImportacao:
    message_id = mensagem.get("internetMessageId") or mensagem["id"]
    registro = _registro(sessao, message_id, anexo_nome)
    if registro:
        registro.tentativas += 1
    else:
        recebido = mensagem.get("receivedDateTime")
        registro = EmailImportacao(
            message_id=message_id,
            anexo_nome=anexo_nome,
            recebido_em=datetime.fromisoformat(recebido.replace("Z", "+00:00")).replace(tzinfo=None) if recebido else None,
            remetente=((mensagem.get("from") or {}).get("emailAddress") or {}).get("address"),
            assunto=(mensagem.get("subject") or "")[:300],
            tentativas=1,
        )
        sessao.add(registro)
    registro.status, registro.candidato_id, registro.erro = status, candidato_id, erro
    registro.processado_em = datetime.utcnow()
    if status == "erro":
        # Erro definitivo: a mensagem vai para "Com erro" e não será lida de
        # novo — o RH precisa saber para importar o currículo à mão.
        cfg = obter_config(sessao)
        criar_alerta(
            sessao, TIPO_EMAIL_CURRICULO_ERRO,
            f"Currículo por e-mail não importado: {anexo_nome or registro.assunto or 'e-mail sem anexo'}",
            f'O e-mail ficou na pasta "{cfg["pasta"]}/{PASTA_ERROS}" da caixa {cfg["caixa"]}. '
            "Confira a mensagem e, se for um currículo, importe-o manualmente pelo Banco de Talentos.",
            dados={"motivo": erro, "remetente": registro.remetente, "assunto": registro.assunto,
                   "anexo": anexo_nome or None},
        )
    sessao.commit()
    return registro


def processar_mensagem(sessao: Session, caixa: str, mensagem: dict) -> str:
    """Devolve o destino da mensagem: "processados", "erros" ou "manter"."""
    message_id = mensagem.get("internetMessageId") or mensagem["id"]
    remetente = ((mensagem.get("from") or {}).get("emailAddress") or {}).get("address")
    origem_email = f'e-mail de {remetente or "remetente desconhecido"} ("{(mensagem.get("subject") or "")[:80]}")'
    anexos = [a for a in graph_listar_anexos(caixa, mensagem["id"])
              if os.path.splitext(a.get("name") or "")[1].lower() in EXTENSOES]
    if not anexos:
        _registrar(sessao, mensagem, "", "erro", erro="Nenhum currículo PDF, DOC ou DOCX anexado.")
        return "erros"

    finais = []
    for anexo in anexos:
        nome = (anexo.get("name") or "curriculo").strip()[:200]
        anterior = _registro(sessao, message_id, nome)
        if anterior and anterior.status in {"importado", "atualizado", "erro", "ignorado"}:
            finais.append(anterior.status)  # já resolvido numa rodada anterior
            continue
        try:
            conteudo = base64.b64decode(anexo.get("contentBytes") or "")
            status, candidato_id = importar_anexo(sessao, conteudo, nome, remetente, origem_email)
            _registrar(sessao, mensagem, nome, status, candidato_id)
            finais.append(status)
        except ErroDefinitivo as erro:
            sessao.rollback()
            _registrar(sessao, mensagem, nome, "erro", erro=str(erro))
            finais.append("erro")
        except Exception as erro:  # ErroTemporario e imprevistos: nova tentativa
            sessao.rollback()
            tentativas = (anterior.tentativas if anterior else 0) + 1
            if tentativas >= MAXIMO_TENTATIVAS:
                _registrar(sessao, mensagem, nome, "erro",
                           erro=f"Desistiu após {tentativas} tentativas: {erro}")
                finais.append("erro")
            else:
                _registrar(sessao, mensagem, nome, "pendente", erro=str(erro))
                finais.append("pendente")

    if "pendente" in finais:
        return "manter"
    return "erros" if "erro" in finais else "processados"


def intervalo_vencido(db: Session, agora: Optional[datetime] = None) -> bool:
    anterior = ultima_execucao(db)
    if anterior is None:
        return True
    intervalo = obter_config(db)["intervalo_min"]
    # Folga de 1 min: o timer roda a cada 5 min e não deve "perder a vez" por segundos.
    return (agora or datetime.utcnow()) - anterior >= timedelta(minutes=intervalo) - timedelta(minutes=1)


def processar_caixa(forcar: bool = False) -> dict:
    """Uma rodada completa. Com `forcar` ignora o intervalo (botão do painel)."""
    sessao = SessionLocal()
    try:
        cfg = obter_config(sessao)
        if not cfg["habilitado"]:
            return {"executado": False, "motivo": "A importação por e-mail está desabilitada."}
        if not forcar and not intervalo_vencido(sessao):
            return {"executado": False, "motivo": "Ainda não chegou o horário da próxima leitura."}
        with _trava() as obtida:
            if not obtida:
                return {"executado": False, "motivo": "Já existe uma leitura da caixa em andamento."}
            resultado = _rodada(sessao, cfg)
        _gravar(sessao, CHAVE_ULTIMA_EXECUCAO, datetime.utcnow().isoformat(timespec="seconds"), AUTOR)
        _gravar(sessao, CHAVE_ULTIMO_RESULTADO, json.dumps(resultado, ensure_ascii=False), AUTOR)
        sessao.commit()
        return resultado
    finally:
        sessao.close()


def _rodada(sessao: Session, cfg: dict) -> dict:
    resultado = {"executado": True, "em": datetime.utcnow().isoformat(timespec="seconds"),
                 "mensagens": 0, "processados": 0, "com_erro": 0, "pendentes": 0, "erro": None}
    caixa = cfg["caixa"]
    try:
        pasta_id = graph_localizar_pasta(caixa, cfg["pasta"])
        if not pasta_id:
            raise ValueError(f'A pasta "{cfg["pasta"]}" não foi encontrada na caixa {caixa}.')
        mensagens = graph_listar_mensagens(caixa, pasta_id)
        destinos = {}
        for mensagem in mensagens:
            resultado["mensagens"] += 1
            destino = processar_mensagem(sessao, caixa, mensagem)
            if destino == "manter":
                resultado["pendentes"] += 1
                continue
            nome_pasta = PASTA_PROCESSADOS if destino == "processados" else PASTA_ERROS
            if nome_pasta not in destinos:
                destinos[nome_pasta] = graph_pasta_filha(caixa, pasta_id, nome_pasta, criar=True)
            graph_mover_mensagem(caixa, mensagem["id"], destinos[nome_pasta])
            resultado["processados" if destino == "processados" else "com_erro"] += 1
    except (graph.GraphError, ValueError) as erro:
        sessao.rollback()
        resultado["erro"] = str(erro)
        print(f"[email-curriculos] {erro}")
        criar_alerta(
            sessao, TIPO_CAIXA_EMAIL_FALHA, "A leitura da caixa de currículos falhou",
            f"Os currículos enviados para {caixa} não estão sendo importados. Confira a pasta e a permissão do "
            "app no Microsoft 365 e use \"Testar conexão\" em Configurações › Currículos por e-mail.",
            chave="caixa", dados={"motivo": str(erro)},
        )
    else:
        resolver_automaticamente(sessao, TIPO_CAIXA_EMAIL_FALHA, "caixa", "leitura normalizada")
    return resultado
