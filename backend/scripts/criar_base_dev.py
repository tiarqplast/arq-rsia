"""Recria a base de DESENVOLVIMENTO a partir de um backup de produção, com os
dados pessoais dos candidatos anonimizados (LGPD).

Uso, a partir de backend/ do ambiente de desenvolvimento:
    .venv/bin/python scripts/criar_base_dev.py [--backup caminho/do.dump]

Sem --backup, usa o backup mais recente da produção. Apaga TODO o conteúdo do
banco configurado no backend/.env e recusa rodar se o nome do banco não
terminar em "_dev" — nunca aponte este script para a produção.

O que é anonimizado: nome, e-mail, CPF, telefone, nascimento, CEP e última
empresa dos candidatos; textos da IAAP que citam o currículo real (análises
de aderência e sugestões de vaga, preservando veredito e pontuação);
motivos/observações livres; descrições da auditoria ligadas a candidatos. Os
currículos reais não são copiados: cada candidato recebe um de oito
currículos fictícios (DOCX) gerados aqui, para as análises IAAP continuarem
funcionando no desenvolvimento. Recrutadores, vagas e perfis ficam como estão.
"""
import argparse
import glob
import json
import os
import random
import subprocess
import sys
import zipfile
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.config import CURRICULOS_DIR, DATABASE_URL  # noqa: E402

BACKUPS_PRODUCAO = "/home/administrator/arq-rsia/backend/backups"

NOMES = ["Ana", "Bruno", "Carla", "Daniel", "Eduarda", "Felipe", "Gabriela", "Henrique", "Isabela", "João",
         "Karina", "Lucas", "Mariana", "Nelson", "Olívia", "Paulo", "Renata", "Sérgio", "Tatiane", "Vinícius"]
SOBRENOMES = ["Almeida", "Barbosa", "Cardoso", "Duarte", "Esteves", "Fonseca", "Guimarães", "Hoffmann", "Lacerda",
              "Macedo", "Nogueira", "Pacheco", "Quintana", "Rezende", "Sampaio", "Teixeira", "Vasconcelos", "Xavier"]

CURRICULOS_FICTICIOS = [
    ("Gerente industrial — transformação plástica", [
        "Formação: Engenharia de Produção; pós-graduação em Gestão Industrial.",
        "12 anos em indústrias de injeção de termoplásticos, com parque de 70 injetoras.",
        "Gerente de Produção: planejamento, ferramentaria, manutenção e qualidade.",
        "Lean Manufacturing (VSM, Kaizen, 5S), Six Sigma Green Belt, OEE, MTBF/MTTR.",
        "ERP SAP e Totvs. Certificações ISO 9001 e IATF 16949.",
    ]),
    ("Engenheiro mecânico — metalurgia", [
        "Formação: Engenharia Mecânica.",
        "8 anos em metalúrgica de estamparia e usinagem; coordenação de produção.",
        "TPM, manutenção preditiva, análise de falhas (FMEA).",
        "Sem experiência com injeção plástica. ERP Protheus.",
    ]),
    ("Supervisor de manutenção — injeção plástica", [
        "Formação: Tecnólogo em Mecatrônica.",
        "6 anos como supervisor de manutenção em fábrica com 30 injetoras.",
        "Ferramentaria de moldes, hidráulica e automação de injetoras.",
        "Kaizen e 5S. Sem experiência de gestão de produção completa.",
    ]),
    ("Engenheira de polímeros — início de carreira", [
        "Formação: Engenharia de Materiais com ênfase em Polímeros.",
        "2 anos como engenheira de processos de injeção e extrusão.",
        "Parametrização de processos, análise de refugo e testes de materiais.",
        "Sem experiência de liderança de equipes.",
    ]),
    ("Coordenador da qualidade", [
        "Formação: Engenharia Química; MBA em Gestão da Qualidade.",
        "9 anos em qualidade industrial (automotivo): auditorias ISO 9001/14001.",
        "CEP, PPAP, APQP, FMEA. Interface com produção, sem gestão direta.",
    ]),
    ("Gerente de loja — varejo", [
        "Formação: Administração de Empresas.",
        "10 anos em gestão de lojas de varejo, metas de vendas e equipes.",
        "Sem experiência industrial.",
    ]),
]
# Os dois casos do alerta de ex-colaborador (ver app/passagem_empresa.py): um
# que trabalhou na Arqplast e um que só a cita na carta de apresentação. Vão
# para poucos candidatos, porque cada currículo que cita a empresa custa uma
# chamada ao Ollama (compartilhado com a produção) na verificação.
CURRICULOS_MENCIONAM_EMPRESA = [
    ("Supervisor de produção", [
        "Formação: Engenharia de Produção.",
        "Empresas: Plastisul (2019–atual), Arqplast (injeção de plásticos, 2015–2019).",
        "Supervisão de turnos, OEE e setup de moldes.",
    ]),
    ("Coordenador industrial", [
        "Formação: Engenharia Mecânica; MBA em Gestão Industrial.",
        "9 anos em indústrias de injeção plástica.",
        "Objetivo: contribuir com a Arqplast como Gerente de Produção.",
    ]),
]


def _docx(caminho, titulo, linhas):
    paragrafos = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(linha)}</w:t></w:r></w:p>' for linha in [titulo, ""] + linhas
    )
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as arquivo:
        arquivo.writestr("[Content_Types].xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'))
        arquivo.writestr("_rels/.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>'))
        arquivo.writestr("word/document.xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body>{paragrafos}</w:body></w:document>'))


def _cpf(rng):
    base = [rng.randint(0, 9) for _ in range(9)]
    for tamanho in (9, 10):
        soma = sum(d * (tamanho + 1 - i) for i, d in enumerate(base))
        base.append((soma * 10 % 11) % 10)
    return "".join(map(str, base))


def _restaurar(backup, url):
    ambiente = dict(os.environ, PGPASSWORD=url.password or "")
    conexao = ["-h", url.host or "127.0.0.1", "-p", str(url.port or 5432), "-U", url.username, "-d", url.database]
    subprocess.run(["psql", *conexao, "-q", "-v", "ON_ERROR_STOP=1", "-c",
                    "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"], env=ambiente, check=True)
    subprocess.run(["pg_restore", *conexao, "--no-owner", "--no-acl", backup], env=ambiente, check=True)


def _anonimizar(engine):
    with engine.begin() as db:
        # Backups anteriores a estas colunas não as trazem. O trecho de
        # evidência é texto do currículo real — nunca herdá-lo; a verificação
        # é refeita sobre os currículos fictícios (scripts/verificar_passagem_empresa.py).
        db.execute(text("ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS passagem_empresa VARCHAR"))
        db.execute(text("ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS passagem_empresa_trecho VARCHAR"))
        db.execute(text("UPDATE candidatos SET passagem_empresa = NULL, passagem_empresa_trecho = NULL"))
        # LinkedIn identifica a pessoa real; perfis externos da Talent IAAP são
        # dados de terceiros — a busca (critérios e custo) fica, os perfis não.
        db.execute(text("ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS linkedin_url VARCHAR"))
        db.execute(text("UPDATE candidatos SET linkedin_url = NULL"))
        if db.execute(text("SELECT to_regclass('public.talent_buscas')")).scalar():
            db.execute(text("UPDATE talent_buscas SET resultados = NULL, "
                            "resultados_expurgados_em = now() AT TIME ZONE 'utc'"))
        for candidato_id, cep, tinha_curriculo in db.execute(text(
                "SELECT id, cep, curriculo_arquivo IS NOT NULL FROM candidatos ORDER BY id")).all():
            rng = random.Random(candidato_id)
            novo_nome = f"{rng.choice(NOMES)} {rng.choice(SOBRENOMES)} {rng.choice(SOBRENOMES)}"
            prefixo_cep = "".join(ch for ch in (cep or "") if ch.isdigit())[:5]
            indice = candidato_id % len(CURRICULOS_FICTICIOS)
            if candidato_id % 25 == 0:
                indice = len(CURRICULOS_FICTICIOS) + (candidato_id // 25) % len(CURRICULOS_MENCIONAM_EMPRESA)
            db.execute(text("""
                UPDATE candidatos SET nome=:nome, email=:email, cpf=:cpf, telefone=:telefone, nascimento=:nascimento,
                    cep=:cep, ultima_empresa=CASE WHEN ultima_empresa IS NULL THEN NULL ELSE :empresa END,
                    curriculo_arquivo=:arquivo, curriculo_nome_original=:nome_arquivo
                WHERE id=:id"""), {
                "id": candidato_id, "nome": novo_nome, "email": f"candidato{candidato_id}@exemplo.test",
                "cpf": _cpf(rng), "telefone": f"(15) 9{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}",
                "nascimento": f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1965, 2000)}",
                "cep": f"{prefixo_cep}-000" if len(prefixo_cep) == 5 else None,
                "empresa": f"Empresa Exemplo {rng.randint(1, 40)}",
                "arquivo": f"ficticio-{indice + 1}.docx" if tinha_curriculo else None,
                "nome_arquivo": f"curriculo-ficticio-{indice + 1}.docx" if tinha_curriculo else None,
            })

        for candidatura_id, veredito, pontuacao in db.execute(text(
                "SELECT id, analise_aderencia_veredito, analise_aderencia_pontuacao FROM candidaturas "
                "WHERE analise_aderencia_texto IS NOT NULL")).all():
            db.execute(text("UPDATE candidaturas SET analise_aderencia_texto=:texto WHERE id=:id"), {
                "id": candidatura_id, "texto": json.dumps({
                    "veredito": veredito, "pontuacao": pontuacao,
                    "pontos_fortes": ["Ponto forte fictício — base de desenvolvimento anonimizada."],
                    "pontos_atencao": ["Ponto de atenção fictício — base de desenvolvimento anonimizada."],
                    "resumo_pratico": "Resumo fictício. Veredito e pontuação originais preservados; "
                                      "use \"Reanalisar aderência\" para gerar uma análise real sobre o currículo fictício.",
                }, ensure_ascii=False)})
        db.execute(text("""
            UPDATE candidaturas SET
                motivo_reprovacao = CASE WHEN motivo_reprovacao IS NULL THEN NULL ELSE 'Motivo fictício (base anonimizada).' END,
                observacao_analise = CASE WHEN observacao_analise IS NULL THEN NULL ELSE 'Observação fictícia (base anonimizada).' END"""))
        db.execute(text("""
            UPDATE sugestoes_vagas_iaap SET
                justificativa = 'Justificativa fictícia — base de desenvolvimento anonimizada (pontuação original preservada).',
                pontos_fortes = 'Ponto forte fictício.', pontos_atencao = 'Ponto de atenção fictício.'"""))
        db.execute(text("""
            UPDATE candidaturas_historico SET observacao = 'Observação fictícia (base anonimizada).'
            WHERE observacao IS NOT NULL AND observacao NOT LIKE 'Incluído em Inscritos%'
              AND observacao NOT LIKE 'Adicionado ao Pipeline%' AND observacao NOT LIKE 'Entrevista agendada para%'
              AND observacao NOT LIKE 'Movido automaticamente%'"""))
        db.execute(text("UPDATE entrevistas SET anotacoes = CASE WHEN anotacoes IS NULL THEN NULL ELSE 'Anotação fictícia.' END, "
                        "local_ou_link = CASE WHEN local_ou_link IS NULL THEN NULL ELSE 'Sala de reunião (fictício)' END"))

        # As descrições desses eventos citam nome, arquivo e dados do currículo
        # original — trocar só o nome não basta, então a descrição inteira sai.
        db.execute(text("""
            UPDATE auditoria_eventos SET descricao = acao || ' (descrição anonimizada na base de desenvolvimento).'
            WHERE entidade IN ('candidato', 'candidatura', 'entrevista')"""))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backup", help="arquivo .dump de produção (padrão: o mais recente)")
    args = parser.parse_args()

    url = make_url(DATABASE_URL)
    if not (url.database or "").endswith("_dev"):
        sys.exit(f"Recusado: o banco configurado é '{url.database}', não um banco de desenvolvimento (*_dev).")
    backup = args.backup or max(glob.glob(os.path.join(BACKUPS_PRODUCAO, "*.dump")), key=os.path.getmtime)
    print(f"Restaurando {backup} em {url.database}…")
    _restaurar(backup, url)

    print("Gerando currículos fictícios…")
    for arquivo in glob.glob(os.path.join(CURRICULOS_DIR, "*")):
        os.remove(arquivo)
    for indice, (titulo, linhas) in enumerate(CURRICULOS_FICTICIOS + CURRICULOS_MENCIONAM_EMPRESA, start=1):
        _docx(os.path.join(CURRICULOS_DIR, f"ficticio-{indice}.docx"), titulo, linhas)

    print("Anonimizando dados pessoais…")
    _anonimizar(create_engine(DATABASE_URL))
    print("Base de desenvolvimento pronta. Para o alerta de ex-colaborador, rode "
          "scripts/verificar_passagem_empresa.py.")


if __name__ == "__main__":
    main()
