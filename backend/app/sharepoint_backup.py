"""Cópia externa dos backups e dos currículos numa pasta do SharePoint.

Roda todo dia depois do backup local (timer deploy/arq-rsia-sharepoint.timer):
- `banco/`: cada backup diário `arq-rsia-*.dump` ainda não enviado; os do
  SharePoint mais antigos que SHAREPOINT_RETENCAO_BANCO_DIAS são apagados.
- `curriculos/`: espelho de backend/storage/curriculos — envia o que é novo ou
  mudou de tamanho e apaga do SharePoint o que saiu do sistema (currículo
  substituído), para um dado pessoal descartado não ficar guardado fora.
  O apagado vai para a lixeira do SharePoint.

Usa o App Registration GRAPH_* com a permissão de aplicação Sites.Selected e
acesso de escrita concedido somente ao site de destino.
"""
import json
import os
import re
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from . import config, graph
from .alertas import TIPO_SHAREPOINT_FALHA, criar_alerta, resolver_automaticamente
from .backup import DESTINO as BACKUPS_DIR
from .database import SessionLocal
from .models import ConfiguracaoSistema

CHAVE_ULTIMO_ENVIO = "sharepoint.ultimo_envio"
PASTA_BANCO = "banco"
PASTA_CURRICULOS = "curriculos"
NOME_BACKUP = re.compile(r"^arq-rsia-(\d{8})-(\d{6})\.dump$")


def configurado() -> bool:
    return bool(graph.credenciais_configuradas() and config.SHAREPOINT_SITE
                and config.SHAREPOINT_BIBLIOTECA and config.SHAREPOINT_PASTA)


def _mensagem_erro(status: int, corpo: str) -> str:
    codigo, mensagem = graph.codigo_e_mensagem(corpo)
    if status in {401, 403}:
        return ("Sem permissão no SharePoint — confirme a permissão Sites.Selected do app e a liberação "
                f"de escrita no site {config.SHAREPOINT_SITE}. ({codigo})")
    if status == 404:
        return f"Site, biblioteca ou pasta não encontrados no SharePoint. ({codigo} {mensagem})".strip()
    return f"SharePoint retornou erro {status}: {codigo} {mensagem}".strip()


def _graph(metodo: str, caminho: str, corpo: dict | None = None, params: dict | None = None) -> dict | None:
    return graph.requisicao(metodo, caminho, corpo, params=params, traduzir_erro=_mensagem_erro)


def _caminho(texto: str) -> str:
    return urllib.parse.quote(texto, safe="/")


def localizar_destino() -> tuple[str, str]:
    """(drive_id, id da pasta configurada)."""
    site = _graph("GET", f"/sites/{config.SHAREPOINT_SITE}") or {}
    biblioteca = urllib.parse.unquote(config.SHAREPOINT_BIBLIOTECA).lower()
    drives = graph.listar_tudo(f"/sites/{site['id']}/drives", {"$select": "id,name,webUrl"}, _mensagem_erro)
    drive = next((
        d for d in drives
        if urllib.parse.unquote(d.get("webUrl", "")).rstrip("/").lower().endswith("/" + biblioteca)
        or d.get("name", "").lower() == biblioteca
    ), None)
    if not drive:
        raise ValueError(f'Biblioteca "{config.SHAREPOINT_BIBLIOTECA}" não encontrada no site {config.SHAREPOINT_SITE}.')
    pasta = _graph("GET", f"/drives/{drive['id']}/root:/{_caminho(config.SHAREPOINT_PASTA)}") or {}
    return drive["id"], pasta["id"]


def subpasta(drive_id: str, pai_id: str, nome: str) -> str:
    try:
        return (_graph("GET", f"/drives/{drive_id}/items/{pai_id}:/{_caminho(nome)}") or {})["id"]
    except graph.GraphError as erro:
        if erro.status != 404:
            raise
    return (_graph("POST", f"/drives/{drive_id}/items/{pai_id}/children",
                   {"name": nome, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"}) or {})["id"]


def listar_arquivos(drive_id: str, pasta_id: str) -> dict:
    """{nome: {"id", "size"}} dos arquivos (não pastas) da pasta."""
    itens = graph.listar_tudo(f"/drives/{drive_id}/items/{pasta_id}/children",
                              {"$select": "id,name,size,file", "$top": "999"}, _mensagem_erro)
    return {i["name"]: {"id": i["id"], "size": i.get("size", 0)} for i in itens if "file" in i}


def enviar(drive_id: str, pasta_id: str, nome: str, caminho_local: Path) -> None:
    graph.enviar_arquivo(f"/drives/{drive_id}/items/{pasta_id}:/{_caminho(nome)}:",
                         caminho_local.read_bytes(), traduzir_erro=_mensagem_erro)


def apagar(drive_id: str, item_id: str) -> None:
    _graph("DELETE", f"/drives/{drive_id}/items/{item_id}")


def _data_do_backup(nome: str) -> Optional[datetime]:
    encontrado = NOME_BACKUP.match(nome)
    return datetime.strptime("".join(encontrado.groups()), "%Y%m%d%H%M%S") if encontrado else None


def sincronizar_banco(drive_id: str, pasta_id: str, agora: Optional[datetime] = None) -> dict:
    remotos = listar_arquivos(drive_id, pasta_id)
    enviados = 0
    for arquivo in sorted(Path(BACKUPS_DIR).glob("arq-rsia-*.dump")):
        if NOME_BACKUP.match(arquivo.name) and remotos.get(arquivo.name, {}).get("size") != arquivo.stat().st_size:
            enviar(drive_id, pasta_id, arquivo.name, arquivo)
            enviados += 1
    limite = (agora or datetime.utcnow()) - timedelta(days=config.SHAREPOINT_RETENCAO_BANCO_DIAS)
    removidos = 0
    for nome, item in remotos.items():
        data = _data_do_backup(nome)
        if data and data < limite:
            apagar(drive_id, item["id"])
            removidos += 1
    return {"enviados": enviados, "removidos": removidos}


def sincronizar_curriculos(drive_id: str, pasta_id: str) -> dict:
    remotos = listar_arquivos(drive_id, pasta_id)
    locais = {p.name: p for p in Path(config.CURRICULOS_DIR).iterdir() if p.is_file()}
    enviados = removidos = 0
    for nome, caminho in sorted(locais.items()):
        if remotos.get(nome, {}).get("size") != caminho.stat().st_size:
            enviar(drive_id, pasta_id, nome, caminho)
            enviados += 1
    for nome, item in remotos.items():
        if nome not in locais:
            apagar(drive_id, item["id"])
            removidos += 1
    return {"enviados": enviados, "removidos": removidos, "total": len(locais)}


def sincronizar() -> dict:
    """Uma rodada completa; grava o resultado para a tela Configurações."""
    resultado = {"em": datetime.utcnow().isoformat(timespec="seconds"), "erro": None}
    if not configurado():
        resultado["erro"] = "Cópia no SharePoint não configurada (SHAREPOINT_* no .env)."
        return resultado
    try:
        drive_id, pasta_id = localizar_destino()
        resultado["banco"] = sincronizar_banco(drive_id, subpasta(drive_id, pasta_id, PASTA_BANCO))
        resultado["curriculos"] = sincronizar_curriculos(drive_id, subpasta(drive_id, pasta_id, PASTA_CURRICULOS))
    except (graph.GraphError, ValueError, KeyError) as erro:
        resultado["erro"] = str(erro)
    sessao = SessionLocal()
    try:
        if resultado["erro"]:
            criar_alerta(
                sessao, TIPO_SHAREPOINT_FALHA, "A cópia para o SharePoint falhou",
                "Os backups e currículos de hoje podem não ter cópia fora do servidor. Confira o motivo e use "
                "\"Enviar ao SharePoint agora\" em Configurações › Backup.",
                chave="sharepoint", dados={"motivo": resultado["erro"]},
            )
        else:
            resolver_automaticamente(sessao, TIPO_SHAREPOINT_FALHA, "sharepoint", "cópia concluída")
        registro = sessao.get(ConfiguracaoSistema, CHAVE_ULTIMO_ENVIO)
        valor = json.dumps(resultado, ensure_ascii=False)
        if registro:
            registro.valor, registro.atualizado_por = valor, "Cópia SharePoint"
        else:
            sessao.add(ConfiguracaoSistema(chave=CHAVE_ULTIMO_ENVIO, valor=valor, atualizado_por="Cópia SharePoint"))
        sessao.commit()
    finally:
        sessao.close()
    return resultado


def ultimo_envio(db) -> Optional[dict]:
    registro = db.get(ConfiguracaoSistema, CHAVE_ULTIMO_ENVIO)
    try:
        return json.loads(registro.valor) if registro else None
    except ValueError:
        return None
