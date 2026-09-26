import json
import os
import secrets

from sqlalchemy.orm import Session

from .models import PerfilAcesso, PerfilVaga, Recrutador, Vaga
from .security import hash_senha

# Perfis de cargo reaproveitáveis — pré-cadastrados a partir das vagas já
# existentes no sistema, para servir de ponto de partida no seletor de
# "Perfil de vaga" do formulário de Cadastro de Vagas.
SEED_PERFIS_VAGA = [
    dict(titulo="Auxiliar de Logística",
         descricao="Apoio no recebimento, separação e expedição de materiais no centro de distribuição de Boituva."),
    dict(titulo="Auxiliar de Produção",
         descricao="Operação de linha de produção, controle de qualidade básico e apoio às equipes de fabricação."),
    dict(titulo="Ferramenteiro",
         descricao="Fabricação, ajuste e manutenção de moldes e ferramentas utilizadas na injeção plástica."),
    dict(titulo="Assistente de Mecânico de Manutenção",
         descricao="Apoio nas rotinas de manutenção preventiva e corretiva de máquinas e equipamentos industriais."),
    dict(titulo="Mecânico de Manutenção de Veículos",
         descricao="Manutenção da frota interna: caminhões, empilhadeiras e veículos de apoio operacional."),
    dict(titulo="Mecânico de Manutenção",
         descricao="Diagnóstico e reparo de máquinas injetoras e equipamentos da linha de produção."),
    dict(titulo="Auxiliar de Produção — Usina de Reciclagem",
         descricao="Atuação direta no processo de reciclagem de plástico, da separação à transformação em matéria-prima."),
    dict(titulo="Oportunidade para Profissionais PCD",
         descricao="Vaga afirmativa com processo seletivo acessível — indique a área de seu interesse na candidatura."),
    dict(titulo="Analista de Recursos Humanos",
         descricao="Buscamos um profissional para apoiar o desenvolvimento do nosso time e contribuir com a experiência das pessoas na empresa.\nAtuará nos processos de recrutamento e seleção, integração de novos colaboradores, treinamento e acompanhamento dos indicadores da área.",
         requisitos_indispensaveis="Formação em Recursos Humanos, Psicologia ou áreas correlatas\nExperiência com recrutamento e seleção\nBoa comunicação, organização e trabalho em equipe",
         requisitos_desejaveis="Vivência no segmento industrial\nConhecimento em indicadores de RH\nFamiliaridade com sistemas de gestão de pessoas"),
]

SEED_VAGAS = [
    dict(titulo="Auxiliar de Logística", area="Logística",
         tipo_contrato="CLT · Efetivo",
         descricao="Apoio no recebimento, separação e expedição de materiais no centro de distribuição de Boituva."),
    dict(titulo="Auxiliar de Produção", area="Produção",
         tipo_contrato="CLT · Efetivo",
         descricao="Operação de linha de produção, controle de qualidade básico e apoio às equipes de fabricação."),
    dict(titulo="Ferramenteiro", area="Manutenção",
         tipo_contrato="CLT · Efetivo",
         descricao="Fabricação, ajuste e manutenção de moldes e ferramentas utilizadas na injeção plástica."),
    dict(titulo="Assistente de Mecânico de Manutenção", area="Manutenção",
         tipo_contrato="CLT · Efetivo",
         descricao="Apoio nas rotinas de manutenção preventiva e corretiva de máquinas e equipamentos industriais."),
    dict(titulo="Mecânico de Manutenção de Veículos", area="Manutenção",
         tipo_contrato="CLT · Efetivo",
         descricao="Manutenção da frota interna: caminhões, empilhadeiras e veículos de apoio operacional."),
    dict(titulo="Mecânico de Manutenção", area="Manutenção",
         tipo_contrato="CLT · Efetivo",
         descricao="Diagnóstico e reparo de máquinas injetoras e equipamentos da linha de produção."),
    dict(titulo="Auxiliar de Produção — Usina de Reciclagem", area="Reciclagem",
         tipo_contrato="CLT · Efetivo",
         descricao="Atuação direta no processo de reciclagem de plástico, da separação à transformação em matéria-prima."),
    dict(titulo="Oportunidade para Profissionais PCD", area="Inclusão",
         tipo_contrato="Vaga afirmativa PCD",
         descricao="Vaga afirmativa com processo seletivo acessível — indique a área de seu interesse na candidatura."),
]


def seed_vagas_if_empty(db: Session):
    if db.query(Vaga).count() > 0:
        return
    for data in SEED_VAGAS:
        db.add(Vaga(**data))
    db.commit()


def seed_perfis_vaga_if_empty(db: Session):
    if db.query(PerfilVaga).count() > 0:
        return
    for data in SEED_PERFIS_VAGA:
        db.add(PerfilVaga(**data))
    db.commit()


def seed_perfil_admin_if_empty(db: Session):
    """O Admin é o único perfil obrigatório e sempre tem acesso total."""
    if db.query(PerfilAcesso).filter(PerfilAcesso.codigo == "admin").first():
        return
    db.add(PerfilAcesso(
        codigo="admin",
        nome="Admin",
        permissoes=json.dumps({
            "dashboard": "editar", "vagas": "editar", "perfis_vaga": "editar",
            "pipeline": "editar", "banco_talentos": "editar",
        }),
    ))
    db.commit()


def garantir_permissoes_recrutador(db: Session):
    """Atualiza as permissões institucionais em perfis já existentes."""
    perfil = db.query(PerfilAcesso).filter(PerfilAcesso.codigo == "recrutador").first()
    if not perfil:
        return
    try:
        permissoes = json.loads(perfil.permissoes)
    except (TypeError, json.JSONDecodeError):
        permissoes = {}
    mudou = False
    if permissoes.get("agenda_entrevistas") not in {"visualizar", "editar"}:
        permissoes["agenda_entrevistas"] = "visualizar"
        mudou = True
    if permissoes.get("headcount") not in {"visualizar", "editar"}:
        permissoes["headcount"] = "editar"
        mudou = True
    if mudou:
        perfil.permissoes = json.dumps(permissoes)
        db.commit()


def seed_recrutador_if_empty(db: Session):
    if db.query(Recrutador).count() > 0:
        return
    email = os.getenv("RECRUTADOR_EMAIL_INICIAL", "ti@arqplast.com.br")
    senha = secrets.token_urlsafe(12)
    db.add(Recrutador(nome="Recrutador Arqplast", email=email, senha_hash=hash_senha(senha)))
    db.commit()

    senha_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "SENHA_INICIAL_RECRUTADOR.txt")
    with open(senha_path, "w") as f:
        f.write(
            "Conta de recrutador criada automaticamente na primeira execução.\n"
            f"E-mail: {email}\n"
            f"Senha inicial: {senha}\n"
            "Troque a senha assim que possível (endpoint POST /api/auth/trocar-senha) "
            "e depois apague este arquivo.\n"
        )
    os.chmod(senha_path, 0o600)


def seed_admin_ldap(db: Session):
    """Garante que o(s) usuário(s) de AD indicados abaixo já entrem com perfil
    admin no primeiro login — não dependem de auto-provisionamento genérico."""
    contas_admin_ldap = ["alisson.santos"]
    for login in contas_admin_ldap:
        existente = db.query(Recrutador).filter(Recrutador.login == login).first()
        if existente:
            if existente.perfil != "admin":
                existente.perfil = "admin"
                db.commit()
            continue
        db.add(
            Recrutador(
                nome=login.replace(".", " ").title(),
                email=f"{login}@arqplast.com.br",
                login=login,
                senha_hash=None,
                perfil="admin",
                ativo=True,
            )
        )
        db.commit()
