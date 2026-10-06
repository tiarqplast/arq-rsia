import json
import os
import re
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import backup_agendamento, config, email_curriculos, graph, outlook_agenda, sharepoint_backup
from ..auditoria import registrar_auditoria
from ..backup import DESTINO as BACKUPS_DIR, caminho_livre, criar_backup, url_libpq
from ..config import DATABASE_URL
from ..database import SessionLocal, engine, get_db
from ..models import Candidato, Candidatura, EmailImportacao, Recrutador
from ..schemas import (
    AgendaOutlookConfigOut,
    AgendaOutlookHabilitadaUpdate,
    BackupOut,
    EmailCurriculosConfigIn,
    EmailCurriculosConfigOut,
    EmailCurriculosTesteIn,
    EmailImportacaoOut,
    ParticipantesPadraoUpdate,
    RestaurarBackupInput,
    TipoReprovacaoCreate,
)
from ..security import get_admin_atual, get_admin_sessao_curta, get_recrutador_atual
from ..tipos_reprovacao import (
    listar_tipos_reprovacao,
    normalizar_nome_tipo_reprovacao,
    salvar_tipos_reprovacao,
)

router = APIRouter(prefix="/api/sistema", tags=["sistema"])

# Frase que o admin precisa digitar para habilitar a restauração — checada de
# novo no backend (o front só a usa para habilitar o botão).
FRASE_CONFIRMACAO_RESTAURACAO = "RESTAURAR BACKUP"
NOME_BACKUP_VALIDO = re.compile(r"^arq-rsia-\d{8}-\d{6}\.dump$")
LOG_RESTAURACOES = BACKUPS_DIR / "restauracoes.log"
TAMANHO_MAXIMO_IMPORTACAO = 100 * 1024 * 1024
# Um dump válido do PostgreSQL mas de outro sistema seria aceito pelo
# pg_restore — e o --clean da restauração misturaria as tabelas dele com as
# nossas. Exigir estas tabelas garante que o arquivo é um backup deste sistema.
TABELAS_OBRIGATORIAS_BACKUP = ("candidatos", "candidaturas", "vagas", "recrutadores")


# Notas de versão exibidas no painel (tela "Notas de versão"). Cada função
# nova ou melhoria visível ao usuário ganha uma entrada no mesmo commit.
NOTAS_VERSAO = Path(__file__).resolve().parents[1] / "notas_versao.json"
TIPOS_NOTA_VERSAO = ("nova_funcao", "melhoria", "correcao")
PACKAGE_JSON = Path(__file__).resolve().parents[3] / "package.json"
VERSAO_SEMANTICA = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def carregar_versao_sistema() -> str:
    """Lê a fonte única da versão, atualizada pelo standard-version."""
    versao = json.loads(PACKAGE_JSON.read_text(encoding="utf-8")).get("version", "")
    if not isinstance(versao, str) or not VERSAO_SEMANTICA.fullmatch(versao):
        raise RuntimeError("Versão inválida no package.json.")
    return versao


def carregar_notas_versao() -> list[dict]:
    """Notas da mais recente para a mais antiga (a ordem do arquivo desempata)."""
    notas = json.loads(NOTAS_VERSAO.read_text(encoding="utf-8"))
    return sorted(notas, key=lambda nota: nota["data"], reverse=True)


@router.get("/notas-versao")
def listar_notas_versao(_recrutador: Recrutador = Depends(get_recrutador_atual)):
    return carregar_notas_versao()


@router.get("/versao")
def obter_versao_sistema(_recrutador: Recrutador = Depends(get_recrutador_atual)):
    return {"versao": carregar_versao_sistema()}


@router.get("/tipos-reprovacao", response_model=list[str])
def listar_tipos_de_reprovacao(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    """O catálogo é lido por qualquer recrutador autenticado que possa abrir
    um modal de reprovação; somente o admin pode acrescentar opções."""
    return listar_tipos_reprovacao(db)


@router.get("/tipos-reprovacao/uso")
def uso_dos_tipos_de_reprovacao(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    """Catálogo com quantas candidaturas foram reprovadas com cada tipo
    (Configurações › Tipos de reprovação)."""
    usos = dict(
        db.query(Candidatura.tipo_reprovacao, func.count(Candidatura.id))
        .filter(Candidatura.tipo_reprovacao.isnot(None))
        .group_by(Candidatura.tipo_reprovacao)
        .all()
    )
    return [{"nome": nome, "usos": usos.get(nome, 0)} for nome in listar_tipos_reprovacao(db)]


@router.post("/tipos-reprovacao", response_model=list[str], status_code=201)
def cadastrar_tipo_de_reprovacao(
    payload: TipoReprovacaoCreate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    nome = normalizar_nome_tipo_reprovacao(payload.nome)
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome do tipo de reprovação.")
    tipos = listar_tipos_reprovacao(db)
    if any(existente.casefold() == nome.casefold() for existente in tipos):
        raise HTTPException(status_code=409, detail="Este tipo de reprovação já está cadastrado.")
    tipos.append(nome)
    salvar_tipos_reprovacao(db, tipos, admin.nome)
    registrar_auditoria(
        db,
        "cadastrou tipo de reprovação",
        "sistema",
        None,
        f'Cadastrou o tipo de reprovação "{nome}".',
        admin.nome,
    )
    db.commit()
    return tipos


def _config_agenda_outlook(db: Session) -> AgendaOutlookConfigOut:
    return AgendaOutlookConfigOut(
        habilitada=outlook_agenda.integracao_habilitada(db),
        disponivel=outlook_agenda.integracao_disponivel(),
        participantes_padrao=outlook_agenda.listar_participantes_padrao(db),
        dominios_permitidos=config.OUTLOOK_DOMINIOS_PERMITIDOS,
        duracao_padrao_min=config.OUTLOOK_DURACAO_PADRAO_MIN,
        convites_redirecionados_para=config.OUTLOOK_REDIRECIONAR_CONVITES_PARA or None,
    )


@router.get("/agenda-outlook", response_model=AgendaOutlookConfigOut)
def obter_config_agenda_outlook(
    db: Session = Depends(get_db),
    _recrutador: Recrutador = Depends(get_recrutador_atual),
):
    """Lido pelos diálogos de agendamento: se a integração está ativa e quais
    participantes (ex.: diretoria) já vêm marcados."""
    return _config_agenda_outlook(db)


@router.put("/agenda-outlook/habilitada", response_model=AgendaOutlookConfigOut)
def salvar_situacao_agenda_outlook(
    payload: AgendaOutlookHabilitadaUpdate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    try:
        outlook_agenda.salvar_integracao_habilitada(db, payload.habilitada, admin.nome)
    except ValueError as erro:
        raise HTTPException(status_code=400, detail=str(erro)) from None
    registrar_auditoria(
        db, "alterou integração com Outlook", "sistema", None,
        f"Convites do Outlook {'ativados' if payload.habilitada else 'desativados'}.",
        admin.nome,
    )
    db.commit()
    return _config_agenda_outlook(db)


@router.put("/agenda-outlook/participantes-padrao", response_model=AgendaOutlookConfigOut)
def salvar_participantes_padrao_outlook(
    payload: ParticipantesPadraoUpdate,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    participantes = outlook_agenda.normalizar_participantes(payload.participantes)
    outlook_agenda.salvar_participantes_padrao(db, participantes, admin.nome)
    registrar_auditoria(
        db,
        "alterou participantes padrão das entrevistas",
        "sistema",
        None,
        "Participantes padrão do Outlook: " + (", ".join(participantes) or "nenhum") + ".",
        admin.nome,
    )
    db.commit()
    return _config_agenda_outlook(db)


def _config_email_curriculos(db: Session) -> EmailCurriculosConfigOut:
    return EmailCurriculosConfigOut(
        **email_curriculos.obter_config(db),
        intervalos_permitidos=list(email_curriculos.INTERVALOS_PERMITIDOS),
        credenciais_configuradas=graph.credenciais_configuradas(),
        ultima_execucao=email_curriculos.ultima_execucao(db),
        ultimo_resultado=email_curriculos.ultimo_resultado(db),
    )


@router.get("/email-curriculos", response_model=EmailCurriculosConfigOut)
def obter_config_email_curriculos(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    return _config_email_curriculos(db)


@router.put("/email-curriculos", response_model=EmailCurriculosConfigOut)
def salvar_config_email_curriculos(
    payload: EmailCurriculosConfigIn,
    db: Session = Depends(get_db),
    admin: Recrutador = Depends(get_admin_atual),
):
    """A caixa configurada passa a ser tratada como canal autorizado de
    recebimento de currículos (equivale à confirmação da importação manual)."""
    try:
        dados = email_curriculos.validar_config(payload.habilitado, payload.caixa, payload.pasta, payload.intervalo_min)
    except ValueError as erro:
        raise HTTPException(status_code=400, detail=str(erro))
    email_curriculos.salvar_config(db, dados, admin.nome)
    situacao = "habilitada" if dados["habilitado"] else "desabilitada"
    registrar_auditoria(
        db, "alterou importação de currículos por e-mail", "sistema", None,
        f'Importação por e-mail {situacao}: caixa {dados["caixa"] or "-"}, pasta "{dados["pasta"] or "-"}", '
        f'a cada {dados["intervalo_min"]} min.',
        admin.nome,
    )
    db.commit()
    return _config_email_curriculos(db)


@router.post("/email-curriculos/testar")
def testar_email_curriculos(payload: EmailCurriculosTesteIn, _admin: Recrutador = Depends(get_admin_atual)):
    try:
        dados = email_curriculos.validar_config(False, payload.caixa, payload.pasta, 15)
        if not dados["caixa"] or not dados["pasta"]:
            raise ValueError("Informe a caixa de e-mail e a pasta.")
        return {"mensagem": email_curriculos.testar_conexao(dados["caixa"], dados["pasta"])}
    except (ValueError, graph.GraphError) as erro:
        raise HTTPException(status_code=400, detail=str(erro))


@router.post("/email-curriculos/processar", status_code=202)
def processar_email_curriculos_agora(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _admin: Recrutador = Depends(get_admin_atual),
):
    if not email_curriculos.obter_config(db)["habilitado"]:
        raise HTTPException(status_code=400, detail="Habilite a importação por e-mail antes de processar.")
    background_tasks.add_task(email_curriculos.processar_caixa, True)
    return {"mensagem": "Leitura da caixa iniciada. O resultado aparece no histórico em alguns minutos."}


@router.get("/email-curriculos/historico", response_model=list[EmailImportacaoOut])
def historico_email_curriculos(
    limite: int = 50, db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual),
):
    linhas = (
        db.query(EmailImportacao, Candidato.nome)
        .outerjoin(Candidato, Candidato.id == EmailImportacao.candidato_id)
        .order_by(EmailImportacao.processado_em.desc(), EmailImportacao.id.desc())
        .limit(max(1, min(limite, 500)))
        .all()
    )
    return [
        EmailImportacaoOut(
            id=registro.id, recebido_em=registro.recebido_em, remetente=registro.remetente,
            assunto=registro.assunto, anexo_nome=registro.anexo_nome, status=registro.status,
            candidato_id=registro.candidato_id, candidato_nome=nome, erro=registro.erro,
            tentativas=registro.tentativas, processado_em=registro.processado_em,
        )
        for registro, nome in linhas
    ]


@router.get("/sharepoint")
def status_sharepoint(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    """Situação da cópia diária no SharePoint (app/sharepoint_backup.py)."""
    return {
        "configurado": sharepoint_backup.configurado(),
        "destino": " / ".join(filter(None, [config.SHAREPOINT_SITE, config.SHAREPOINT_BIBLIOTECA, config.SHAREPOINT_PASTA])),
        "retencao_banco_dias": config.SHAREPOINT_RETENCAO_BANCO_DIAS,
        "ultimo_envio": sharepoint_backup.ultimo_envio(db),
    }


@router.post("/sharepoint/enviar", status_code=202)
def enviar_sharepoint_agora(background_tasks: BackgroundTasks, admin: Recrutador = Depends(get_admin_atual),
                            db: Session = Depends(get_db)):
    if not sharepoint_backup.configurado():
        raise HTTPException(status_code=400, detail="A cópia no SharePoint não está configurada no servidor.")
    registrar_auditoria(db, "enviou cópia ao SharePoint", "sistema", None,
                        "Disparou manualmente a cópia de backups e currículos para o SharePoint.", admin.nome)
    db.commit()
    background_tasks.add_task(sharepoint_backup.sincronizar)
    return {"mensagem": "Cópia para o SharePoint iniciada. O resultado aparece aqui em alguns minutos."}


def _retencao_configurada() -> int:
    sessao = SessionLocal()
    try:
        return backup_agendamento.obter(sessao)["retencao_dias"]
    finally:
        sessao.close()


class AgendamentoBackupIn(BaseModel):
    habilitado: bool
    dias: list[int]
    horarios: list[str]
    retencao_dias: int


def _agendamento_backup(db: Session) -> dict:
    cfg = backup_agendamento.obter(db)
    ultima = backup_agendamento.execucao_registrada(db)
    return {
        **cfg,
        "dias_semana": backup_agendamento.DIAS_SEMANA,
        "retencoes_permitidas": backup_agendamento.RETENCOES_PERMITIDAS,
        "proximas_execucoes": [h.isoformat() for h in backup_agendamento.proximas_execucoes(cfg)],
        "ultima_execucao": ultima.isoformat(timespec="seconds") if ultima else None,
        "verificador": backup_agendamento.situacao_do_timer(),
        "sharepoint_horario": "02:45" if sharepoint_backup.configurado() else None,
    }


@router.get("/backups/agendamento")
def obter_agendamento_backup(db: Session = Depends(get_db), _admin: Recrutador = Depends(get_admin_atual)):
    """Agendamento ativo do backup automático (horários locais de Boituva)."""
    return _agendamento_backup(db)


@router.put("/backups/agendamento")
def salvar_agendamento_backup(
    payload: AgendamentoBackupIn, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual),
):
    try:
        cfg = backup_agendamento.validar(payload.habilitado, payload.dias, payload.horarios, payload.retencao_dias)
    except ValueError as erro:
        raise HTTPException(status_code=400, detail=str(erro)) from None
    backup_agendamento.salvar(db, cfg, admin.nome)
    dias = ", ".join(backup_agendamento.DIAS_SEMANA[d] for d in cfg["dias"]) or "nenhum dia"
    registrar_auditoria(
        db, "alterou agendamento de backup", "sistema", None,
        (f"Backup automático {'ativado' if cfg['habilitado'] else 'desativado'}: {dias}, às "
         f"{', '.join(cfg['horarios']) or '—'}; retenção de {cfg['retencao_dias']} dias."),
        admin.nome,
    )
    db.commit()
    return _agendamento_backup(db)


@router.get("/backups", response_model=list[BackupOut])
def listar_backups(_admin: Recrutador = Depends(get_admin_atual)):
    if not BACKUPS_DIR.exists():
        return []
    arquivos = sorted(BACKUPS_DIR.glob("arq-rsia-*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        BackupOut(nome=arquivo.name, tamanho_bytes=arquivo.stat().st_size, criado_em=arquivo.stat().st_mtime)
        for arquivo in arquivos
    ]


@router.post("/backups", response_model=BackupOut, status_code=201)
def criar_backup_agora(db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    try:
        arquivo = criar_backup(backup_agendamento.obter(db)["retencao_dias"])
    except (RuntimeError, subprocess.CalledProcessError) as erro:
        raise HTTPException(status_code=500, detail=f"Não foi possível gerar o backup: {erro}")
    registrar_auditoria(db, "gerou backup", "sistema", None, f"Gerou o backup manual {arquivo.name}.", admin.nome)
    db.commit()
    return BackupOut(nome=arquivo.name, tamanho_bytes=arquivo.stat().st_size, criado_em=arquivo.stat().st_mtime)


@router.get("/backups/{nome_arquivo}/download")
def baixar_backup(nome_arquivo: str, db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    # O dump contém todos os dados pessoais dos candidatos: só nomes no
    # formato gerado pelo sistema (impede baixar outro arquivo do servidor) e
    # cada download fica registrado na auditoria.
    if not NOME_BACKUP_VALIDO.match(nome_arquivo):
        raise HTTPException(status_code=400, detail="Nome de arquivo de backup inválido.")
    caminho = BACKUPS_DIR / nome_arquivo
    if not caminho.is_file():
        raise HTTPException(status_code=404, detail="Backup não encontrado.")
    registrar_auditoria(db, "baixou backup", "sistema", None, f"Baixou o backup {nome_arquivo}.", admin.nome)
    db.commit()
    return FileResponse(caminho, media_type="application/octet-stream", filename=nome_arquivo)


@router.post("/backups/importar", response_model=BackupOut, status_code=201)
def importar_backup(arquivo: UploadFile = File(...), db: Session = Depends(get_db), admin: Recrutador = Depends(get_admin_atual)):
    """Guarda um backup enviado pelo admin (ex.: um baixado antes) na pasta de
    backups, para depois ser restaurado pelo fluxo normal — não restaura nada."""
    nome_original = Path(arquivo.filename or "").name
    if not nome_original.lower().endswith(".dump"):
        raise HTTPException(status_code=400, detail="Envie um arquivo .dump gerado pelo backup do sistema.")
    BACKUPS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Nome oculto e sem o padrão arq-rsia-*.dump: enquanto não for validado,
    # não aparece na lista nem pode ser restaurado.
    temporario = BACKUPS_DIR / f".importando-{uuid.uuid4().hex}.partial"
    try:
        tamanho = 0
        with open(temporario, "wb") as saida:
            while bloco := arquivo.file.read(1024 * 1024):
                tamanho += len(bloco)
                if tamanho > TAMANHO_MAXIMO_IMPORTACAO:
                    raise HTTPException(status_code=413, detail="O backup deve ter no máximo 100 MB.")
                saida.write(bloco)
        if not tamanho:
            raise HTTPException(status_code=400, detail="O arquivo enviado está vazio.")
        conteudo = subprocess.run(["pg_restore", "--list", str(temporario)], capture_output=True, text=True)
        if conteudo.returncode != 0:
            raise HTTPException(status_code=400, detail="O arquivo não é um backup válido do PostgreSQL.")
        faltando = [t for t in TABELAS_OBRIGATORIAS_BACKUP if not re.search(rf"TABLE public {t}(\s|$)", conteudo.stdout, re.M)]
        if faltando:
            raise HTTPException(status_code=400, detail="O arquivo é um backup do PostgreSQL, mas não deste sistema.")

        if NOME_BACKUP_VALIDO.match(nome_original):
            nome = nome_original
            if (BACKUPS_DIR / nome).exists():
                raise HTTPException(status_code=409, detail=f"Já existe um backup chamado {nome} no servidor.")
        else:
            # Arquivo renomeado: ganha um nome no padrão do sistema — sem ele
            # não aparece na lista nem pode ser restaurado.
            nome = caminho_livre(BACKUPS_DIR).name
        destino = BACKUPS_DIR / nome
        temporario.rename(destino)
    finally:
        temporario.unlink(missing_ok=True)

    registrar_auditoria(db, "importou backup", "sistema", None, f"Importou o backup {nome} (arquivo enviado: {nome_original}).", admin.nome)
    db.commit()
    return BackupOut(nome=nome, tamanho_bytes=destino.stat().st_size, criado_em=destino.stat().st_mtime)


def _encerrar_outras_conexoes() -> None:
    """pg_restore --clean precisa de lock exclusivo pra dropar cada tabela —
    qualquer outra conexão (nossa própria, de outro recrutador logado, ou
    ociosa no pool do SQLAlchemy) trava o DROP indefinidamente. Encerra tudo
    à força por psql, numa conexão isolada que se desconecta sozinha ao sair."""
    engine.dispose()
    subprocess.run(
        [
            "psql", url_libpq(DATABASE_URL), "-c",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid();",
        ],
        check=True, capture_output=True, text=True,
    )


def _reiniciar_processo_em_thread() -> None:
    # Roda numa thread própria (não BackgroundTasks) para não depender do
    # ciclo de resposta HTTP terminar direito — se o cliente já tiver
    # desconectado (comum depois de um pg_restore demorado), o BackgroundTasks
    # pode nunca disparar. O systemd tem Restart=on-failure: sair com código
    # != 0 basta para o serviço subir de novo sozinho, sem precisar de
    # sudo/systemctl a partir da própria API.
    def alvo():
        time.sleep(0.5)
        os._exit(1)
    threading.Thread(target=alvo, daemon=True).start()


@router.post("/restaurar")
def restaurar_backup(
    payload: RestaurarBackupInput,
    admin: Recrutador = Depends(get_admin_sessao_curta),
):
    if payload.confirmacao != FRASE_CONFIRMACAO_RESTAURACAO:
        raise HTTPException(status_code=400, detail=f'Digite exatamente "{FRASE_CONFIRMACAO_RESTAURACAO}" para confirmar.')

    nome_arquivo = Path(payload.nome_arquivo).name
    if not NOME_BACKUP_VALIDO.match(nome_arquivo):
        raise HTTPException(status_code=400, detail="Nome de arquivo de backup inválido.")
    caminho = BACKUPS_DIR / nome_arquivo
    if not caminho.exists():
        raise HTTPException(status_code=404, detail="Backup não encontrado.")
    if not DATABASE_URL.startswith("postgresql"):
        raise HTTPException(status_code=400, detail="Restauração exige PostgreSQL.")

    # Rede de segurança: nunca restaura sem antes guardar o estado atual —
    # se algo der errado, dá para voltar a partir deste backup automático.
    try:
        backup_seguranca = criar_backup(_retencao_configurada())
    except (RuntimeError, subprocess.CalledProcessError) as erro:
        raise HTTPException(status_code=500, detail=f"Abortado: não foi possível gerar o backup de segurança antes de restaurar: {erro}")

    # Log em ARQUIVO (fora do banco) antes de restaurar: um evento de
    # auditoria gravado no banco agora seria apagado pelo próprio pg_restore
    # --clean logo abaixo, já que ele sobrescreve a tabela de auditoria com o
    # conteúdo (mais antigo) do backup escolhido. Isso garante que a
    # restauração fique registrada mesmo que algo dê errado no meio do processo.
    with open(LOG_RESTAURACOES, "a", encoding="utf-8") as log:
        log.write(
            f"{datetime.utcnow().isoformat()}Z | {admin.nome} | restaurando {nome_arquivo} "
            f"| backup de segurança: {backup_seguranca.name}\n"
        )

    try:
        _encerrar_outras_conexoes()
        subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "-d", url_libpq(DATABASE_URL), str(caminho)],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as erro:
        with open(LOG_RESTAURACOES, "a", encoding="utf-8") as log:
            log.write(f"{datetime.utcnow().isoformat()}Z | FALHA ao restaurar {nome_arquivo}: {erro.stderr[:500]}\n")
        raise HTTPException(
            status_code=500,
            detail=f"Falha ao restaurar — o banco pode estar em estado parcial. Backup de segurança disponível: {backup_seguranca.name}. Detalhe: {erro.stderr[:500]}",
        )

    # Só agora, com o banco já restaurado, o evento de auditoria sobrevive —
    # ele entra na tabela que acabou de ser recriada pelo restore, usando uma
    # sessão nova e já fechando em seguida.
    db_pos_restore = SessionLocal()
    try:
        registrar_auditoria(
            db_pos_restore, "restaurou backup", "sistema", None,
            f"Restaurou o backup {nome_arquivo} (backup de segurança do estado anterior: {backup_seguranca.name}).",
            admin.nome,
        )
        db_pos_restore.commit()
    finally:
        db_pos_restore.close()

    _reiniciar_processo_em_thread()
    return {
        "detail": f"Backup {nome_arquivo} restaurado com sucesso. A API está reiniciando automaticamente — aguarde alguns segundos e atualize a página.",
        "backup_seguranca": backup_seguranca.name,
    }
