import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
PPTX = AQUI / "apresentacao-parte-2-g10.pptx"
PDF = RAIZ / "apresentacao-parte-2-g10.pdf"

LARANJA = RGBColor(0xF0, 0x5A, 0x28)
LARANJA_SUAVE = RGBColor(0xFD, 0xF2, 0xED)
TEXTO = RGBColor(0x1C, 0x1C, 0x1C)
CINZA = RGBColor(0x5F, 0x63, 0x68)
CINZA_CLARO = RGBColor(0xBD, 0xBD, 0xBD)
LINHA = RGBColor(0xE0, 0xE2, 0xE6)
FUNDO_SUAVE = RGBColor(0xF5, 0xF6, 0xF8)
BRANCO = RGBColor(0xFF, 0xFF, 0xFF)
FONTE = "Arial"
NOMES_CATEGORIA = {"dermocosmeticos": "dermocosméticos"}


def br(n, casas=0):
    return f"{n:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ler(caminho):
    arq = RAIZ / caminho
    return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None


def numeros():
    esperado = ler("parte-2/verificacao/esperado.json")
    custo_local = ler("evidencias/local/08-custo-estimado-local.json")
    particoes = ler("evidencias/local/05-backfill-particoes.json")
    antiprova = ler("evidencias/local/03-antiprova-modo-append.json")
    resumo_local = (RAIZ / "evidencias/local/00-resumo-validacao-local.md").read_text(encoding="utf-8")
    passa_local = re.search(r"\*\*(\d+) PASSA / (\d+) FALHA\*\*", resumo_local)
    custo_aws = ler("evidencias/aws/custo-athena.json")
    verifica_aws = RAIZ / "evidencias/aws/08-verifica.txt"
    resultado_aws = re.findall(r"RESULTADO: (\d+) PASSA \| (\d+) FALHA", verifica_aws.read_text()) if verifica_aws.exists() else []
    recursos = {}
    for chave, arquivo, verbo in (
        ("apply", "04-terraform-apply.txt", "added"),
        ("destroy", "09-terraform-destroy.txt", "destroyed"),
        ("boot_apply", "03-bootstrap-apply.txt", "added"),
        ("boot_destroy", "10-bootstrap-destroy.txt", "destroyed"),
    ):
        arq = RAIZ / "evidencias/aws" / arquivo
        achado = re.search(rf"Resources: (\d+) {verbo}", arq.read_text()) if arq.exists() else None
        recursos[chave] = int(achado.group(1)) if achado else None
    pos = [RAIZ / "evidencias/aws" / n for n in ("09-verifica-pos-destroy.txt", "10-verifica-pos-destroy-com-bootstrap.txt")]
    pos_ok = all(a.exists() and "RESULTADO: 1 PASSA | 0 FALHA" in a.read_text() for a in pos)
    if custo_aws and custo_aws["refined"]["bytes"]:
        bytes_consulta = {c: custo_aws[c]["bytes"] for c in ("raw", "trusted", "refined")}
        fonte_bytes = "Athena real (DataScannedInBytes)"
    else:
        bytes_consulta = {c: custo_local[f"consulta_{c}"]["bytes"] for c in ("raw", "trusted", "refined")}
        fonte_bytes = "estimativa local"
    return {
        "esperado": esperado,
        "custo_local": custo_local,
        "particoes": particoes,
        "antiprova": antiprova,
        "passa_local": passa_local.groups() if passa_local else ("?", "?"),
        "resultado_aws": resultado_aws[-1] if resultado_aws else None,
        "recursos": recursos,
        "pos_destroy_ok": pos_ok,
        "bytes": bytes_consulta,
        "fonte_bytes": fonte_bytes,
    }


def sem_efeitos(forma):
    for estilo in forma._element.findall(qn("p:style")):
        forma._element.remove(estilo)


def estilo_run(run, tamanho, cor=TEXTO, negrito=False, fonte=FONTE):
    run.font.name = fonte
    run.font.size = Pt(tamanho)
    run.font.bold = negrito
    run.font.color.rgb = cor


def caixa_texto(slide, x, y, w, h, ancora=MSO_ANCHOR.TOP):
    caixa = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = caixa.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = ancora
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    return tf


def frase(slide, x, y, w, h, texto, tamanho, cor=TEXTO, negrito=False, alinhamento=PP_ALIGN.LEFT, fonte=FONTE, ancora=MSO_ANCHOR.TOP):
    tf = caixa_texto(slide, x, y, w, h, ancora=ancora)
    p = tf.paragraphs[0]
    p.alignment = alinhamento
    estilo_run(p.add_run(), tamanho, cor, negrito, fonte)
    p.runs[-1].text = texto
    return tf


def retangulo(slide, x, y, w, h, preenchimento=None, borda=None, espessura=1.25):
    forma = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    if preenchimento is None:
        forma.fill.background()
    else:
        forma.fill.solid()
        forma.fill.fore_color.rgb = preenchimento
    if borda is None:
        forma.line.fill.background()
    else:
        forma.line.color.rgb = borda
        forma.line.width = Pt(espessura)
    sem_efeitos(forma)
    return forma


def texto_em(forma, linhas, alinhamento=PP_ALIGN.CENTER, margem_x=0.14, margem_y=0.08):
    tf = forma.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(margem_x)
    tf.margin_top = tf.margin_bottom = Inches(margem_y)
    for i, item in enumerate(linhas):
        txt, tam, cr, neg = item[:4]
        esp_antes = item[4] if len(item) > 4 else 0
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = alinhamento
        if esp_antes:
            p.space_before = Pt(esp_antes)
        estilo_run(p.add_run(), tam, cr, neg)
        p.runs[-1].text = txt
    return forma


def seta(slide, x1, y1, x2, y2, cor=CINZA, espessura=2.0):
    linha = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    linha.line.color.rgb = cor
    linha.line.width = Pt(espessura)
    sem_efeitos(linha)
    ln = linha.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return linha


def card(slide, x, y, w, h, valor, rotulo, cor=TEXTO, tamanho=36, detalhe=None, fundo=FUNDO_SUAVE, borda=None, espessura=1.5):
    forma = retangulo(slide, x, y, w, h, preenchimento=fundo, borda=borda, espessura=espessura)
    linhas = [(valor, tamanho, cor, True, 0), (rotulo, 16, TEXTO, True, 6)]
    if detalhe:
        linhas.append((detalhe, 13, CINZA, False, 4))
    texto_em(forma, linhas)
    return forma


def tabela_limpa(slide, x, y, w, larguras, linhas, altura_linha, estilo):
    tabela = slide.shapes.add_table(
        len(linhas), len(larguras), Inches(x), Inches(y), Inches(w), Inches(altura_linha * len(linhas))
    ).table
    for j, largura in enumerate(larguras):
        tabela.columns[j].width = Inches(largura)
    for i, linha in enumerate(linhas):
        tabela.rows[i].height = Inches(altura_linha)
        for j, valor in enumerate(linha):
            celula = tabela.cell(i, j)
            celula.fill.solid()
            celula.fill.fore_color.rgb = FUNDO_SUAVE if i == 0 else BRANCO
            celula.vertical_anchor = MSO_ANCHOR.MIDDLE
            celula.margin_left = Inches(0.18)
            celula.margin_right = Inches(0.12)
            p = celula.text_frame.paragraphs[0]
            tamanho, cor, negrito, alinhamento = estilo(i, j, valor)
            p.alignment = alinhamento
            estilo_run(p.add_run(), tamanho, cor, negrito)
            p.runs[-1].text = valor
    tabela.first_row = False
    tabela.horz_banding = False
    return tabela


def grafico_barras(slide, x, y, w, h, categorias, valores, rotulos, cores, maximo=None):
    dados = CategoryChartData()
    dados.categories = categorias
    dados.add_series("valor", valores)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), dados)
    ch = gf.chart
    ch.has_legend = False
    ch.has_title = False
    ch.font.name = FONTE
    ch.font.size = Pt(14)
    ch.font.color.rgb = TEXTO
    plot = ch.plots[0]
    plot.gap_width = 55
    plot.vary_by_categories = False
    eixo_cat = ch.category_axis
    eixo_cat.reverse_order = True
    eixo_cat.format.line.color.rgb = CINZA_CLARO
    eixo_cat.has_major_gridlines = False
    eixo_cat.tick_labels.font.size = Pt(14)
    eixo_val = ch.value_axis
    eixo_val.visible = False
    eixo_val.has_major_gridlines = False
    eixo_val.minimum_scale = 0
    if maximo:
        eixo_val.maximum_scale = maximo
    serie = plot.series[0]
    for i, cor in enumerate(cores):
        ponto = serie.points[i]
        ponto.format.fill.solid()
        ponto.format.fill.fore_color.rgb = cor
        ponto.format.line.fill.background()
        rotulo = ponto.data_label
        rotulo.has_text_frame = True
        rotulo.text_frame.text = rotulos[i]
        rotulo.position = XL_LABEL_POSITION.OUTSIDE_END
        for run in rotulo.text_frame.paragraphs[0].runs:
            estilo_run(run, 14, TEXTO, cor == LARANJA)
    return ch


class Deck:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width = Inches(13.333)
        self.prs.slide_height = Inches(7.5)
        self.n = 0
        for parte in [self.prs.slide_master, *self.prs.slide_layouts]:
            for marcador in parte.element.iter(qn("a:buChar")):
                marcador.set("char", "■")

    def capa(self, notas):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        s.notes_slide.notes_text_frame.text = notas
        return s

    def slide(self, secao, titulo, notas):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        retangulo(s, 0.75, 0.42, 0.14, 0.14, preenchimento=LARANJA)
        frase(s, 0.98, 0.34, 8.0, 0.3, secao.upper(), 11, LARANJA, negrito=True)
        frase(s, 0.75, 0.66, 11.85, 0.65, titulo, 28, TEXTO, negrito=True, ancora=MSO_ANCHOR.MIDDLE)
        linha = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(0.75), Inches(1.38), Inches(12.58), Inches(1.38))
        linha.line.color.rgb = LINHA
        linha.line.width = Pt(1)
        sem_efeitos(linha)
        frase(s, 0.75, 6.96, 9.0, 0.32, "Grupo 10 · Data Lake de Farmácia Online · EDA 2026.2", 11, CINZA)
        frase(s, 11.6, 6.96, 1.0, 0.32, f"{self.n}/10", 11, CINZA, alinhamento=PP_ALIGN.RIGHT)
        s.notes_slide.notes_text_frame.text = notas
        return s


def construir(dados):
    e = dados["esperado"]
    cl = dados["custo_local"]
    tf_ = e["trusted_final"]
    cd = e["carga_diaria"]
    resposta = e["resposta_final"]["linhas"]
    by = dados["bytes"]
    reducao = by["raw"] / by["refined"]
    part = dados["particoes"]
    anti = dados["antiprova"]
    rc = dados["recursos"]
    real = bool(dados["resultado_aws"] and rc["apply"] and rc["destroy"])
    descartes = cd["descartes"]["preco_invalido"] + cd["descartes"]["quantidade_invalida"]
    deck = Deck()

    # SLIDE 1 — CAPA (o que é o projeto em 3 segundos)
    s = deck.capa(
        "0:00 a 0:15. \"Somos o Grupo 10. Construímos um Data Lake na AWS para uma farmácia online: "
        "pegamos vendas que chegam em CSV bruto e sujo e transformamos em três camadas (raw, trusted e refined) "
        "para responder receita e ticket médio por categoria em segundos, gastando quase nada.\""
    )
    retangulo(s, 0.75, 1.35, 0.22, 0.22, preenchimento=LARANJA)
    frase(s, 1.1, 1.32, 10.0, 0.35, "PROJETO DE ENGENHARIA DE DADOS · AWS", 13, LARANJA, negrito=True)
    frase(s, 0.75, 1.85, 11.8, 1.05, "Data Lake de Farmácia Online", 48, TEXTO, negrito=True)
    frase(s, 0.75, 2.95, 11.8, 0.65, "Do CSV bruto e sujo à resposta comercial em 3 camadas", 24, CINZA)

    # Mini mapa visual na capa
    pilulas = [
        ("RAW", "CSV bruto · 28,9 MB", FUNDO_SUAVE, LINHA, TEXTO),
        ("TRUSTED", "Parquet limpo · 0,82 MB", FUNDO_SUAVE, CINZA, TEXTO),
        ("REFINED", "Pronto p/ negócio · 6,8 KB", LARANJA_SUAVE, LARANJA, LARANJA),
    ]
    for (tit, sub, fnd, brd, cor_t), x in zip(pilulas, (0.75, 4.95, 9.15)):
        bx = retangulo(s, x, 4.15, 3.45, 1.15, preenchimento=fnd, borda=brd, espessura=1.75)
        texto_em(bx, [(tit, 18, cor_t, True, 0), (sub, 14, CINZA, False, 4)])
    seta(s, 4.26, 4.72, 4.88, 4.72, CINZA)
    seta(s, 8.46, 4.72, 9.08, 4.72, LARANJA)

    frase(s, 0.75, 6.05, 11.8, 0.35, "Grupo 10 · EDA 2026.2 · CESAR School", 15, TEXTO, negrito=True)
    frase(s, 0.75, 6.42, 11.8, 0.35, "Parte 2 (AV2) · Prof. Carlos Diego · 02/12/2026", 14, CINZA)

    # SLIDE 2 — O PROBLEMA E O OBJETIVO (por que o projeto existe)
    s = deck.slide(
        "01 · Contexto e objetivo",
        "Dados chegam sujos; o negócio quer resposta rápida",
        "0:15 a 0:45. Explicar para quem não conhece o projeto: todo dia chegam vendas em CSV de uma farmácia online. "
        f"Nossa massa determinística (seed {e['seed']}) simula 60 dias: {br(e['raw']['linhas'])} linhas em {e['raw']['arquivos']} CSVs (28,9 MB), "
        "sujos de propósito com categorias despadronizadas, datas no formato brasileiro, preços/quantidades inválidos, "
        "arquivos reenviados (duplicatas) e um lote que chega 10 dias atrasado. O objetivo do projeto é transformar esses "
        "dados na AWS para responder qual categoria traz mais receita e qual o ticket médio por pedido nos últimos 30 dias "
        f"(data fixa {e['data_referencia']}, sem CURRENT_DATE, garantindo reprodutibilidade).",
    )
    # Painel esquerdo: Entrada (o problema)
    retangulo(s, 0.75, 1.7, 5.45, 4.9, preenchimento=FUNDO_SUAVE, borda=LINHA, espessura=1.25)
    frase(s, 1.05, 1.92, 4.85, 0.35, "ENTRADA · O QUE CHEGA TODO DIA", 12, CINZA, negrito=True)
    frase(s, 1.05, 2.32, 4.85, 0.55, f"{br(e['raw']['linhas'])} linhas em 63 CSVs", 26, TEXTO, negrito=True)
    frase(s, 1.05, 2.86, 4.85, 0.35, "60 dias de vendas · 28,9 MB sem padronização", 14, CINZA)
    problemas = [
        ("18.223", "categorias com grafia diferente"),
        ("12.387", "datas no formato DD/MM/AAAA"),
        (br(descartes), "preço ou qtd inválidos"),
        (f"{br(cd['duplicatas_removidas'])} + {br(cd['fora_da_janela'])}", "duplicatas e lote 10d atrasado"),
    ]
    for idx, (num, desc) in enumerate(problemas):
        y_row = 3.45 + idx * 0.72
        row_box = retangulo(s, 1.05, y_row, 4.85, 0.58, preenchimento=BRANCO, borda=LINHA, espessura=1.0)
        frase(s, 1.2, y_row + 0.12, 1.5, 0.36, num, 15, LARANJA if idx == 3 else TEXTO, negrito=True)
        frase(s, 2.72, y_row + 0.13, 3.08, 0.36, desc, 13.5, CINZA)

    # Seta central
    seta(s, 6.32, 4.15, 7.0, 4.15, LARANJA, espessura=2.75)
    frase(s, 6.18, 4.32, 0.96, 0.35, "Data Lake", 11, LARANJA, negrito=True, alinhamento=PP_ALIGN.CENTER)

    # Painel direito: Objetivo (pergunta de negócio)
    retangulo(s, 7.12, 1.7, 5.45, 4.9, preenchimento=LARANJA_SUAVE, borda=LARANJA, espessura=1.75)
    frase(s, 7.42, 1.92, 4.85, 0.35, "OBJETIVO · PERGUNTA DE NEGÓCIO", 12, LARANJA, negrito=True)
    frase(
        s, 7.42, 2.42, 4.85, 1.85,
        "Qual categoria gera mais receita e qual o ticket médio por pedido nos últimos 30 dias?",
        24, TEXTO, negrito=True,
    )
    metas = [
        ("Data fixa: 30/11/2026", "mesmo resultado em qualquer dia (sem NOW)"),
        ("Custo mínimo no Athena", "ler KB em vez de dezenas de MB"),
        ("Acesso controlado", "ocultar dados pessoais por perfil"),
    ]
    for idx, (tit, sub) in enumerate(metas):
        y_m = 4.45 + idx * 0.68
        retangulo(s, 7.42, y_m, 4.85, 0.56, preenchimento=BRANCO, borda=LINHA, espessura=1.0)
        frase(s, 7.58, y_m + 0.04, 4.55, 0.28, tit, 14, TEXTO, negrito=True)
        frase(s, 7.58, y_m + 0.28, 4.55, 0.25, sub, 12, CINZA)

    # SLIDE 3 — A JORNADA DA TRANSFORMAÇÃO (o coração do projeto)
    s = deck.slide(
        "02 · Arquitetura e transformação",
        "Como os dados mudam da Raw até a Refined na AWS",
        "0:45 a 1:30. Este é o coração do projeto. Toda a infra sobe com um terraform apply (módulo lake-farmacia, "
        "workspace prod, state S3 + lock DynamoDB, schemas no Glue Catalog sem crawler e partition projection). "
        "Na Raw guardamos o CSV exatamente como chegou (305.645 linhas, 28,9 MB), particionado por dia de chegada. "
        "O primeiro job Glue (PySpark) limpa, converte para Parquet Snappy e deduplica por item_id, gerando a Trusted "
        "(292.817 itens, particionada por dia do pedido, leitura cai para 0,82 MB). "
        "O segundo job agrega por categoria e dia, removendo cancelados e cliente_id, criando a Refined com apenas 300 linhas "
        "(leitura de 6,8 KB — 4.274x menos dados).",
    )
    estagios = [
        ("1. RAW", "Pouso imutável", "CSV · 28,9 MB lidos", f"{br(e['raw']['linhas'])} linhas",
         "Arquivo original sem alteração", "Partição: dia de chegada", BRANCO, CINZA, TEXTO),
        ("2. TRUSTED", "Dado limpo e único", "Parquet · 0,82 MB lidos", f"{br(tf_['linhas'])} itens",
         "1 linha por item_id, sem duplicata", "Partição: dia do pedido", BRANCO, TEXTO, TEXTO),
        ("3. REFINED", "Pronto para o negócio", "Parquet · 6,8 KB lidos", "300 linhas",
         "Categoria × dia · sem cliente_id", "4.274,1x menos dados lidos", LARANJA_SUAVE, LARANJA, LARANJA),
    ]
    for (nome, papel, fmt, metrica, l1, l2, fnd, brd, cor_m), x in zip(estagios, (0.75, 5.01, 9.27)):
        retangulo(s, x, 1.72, 3.31, 3.45, preenchimento=fnd, borda=brd, espessura=2.0)
        frase(s, x + 0.2, 1.9, 2.9, 0.35, nome, 18, cor_m, negrito=True)
        frase(s, x + 0.2, 2.24, 2.9, 0.3, papel, 13, CINZA)
        badge = retangulo(s, x + 0.2, 2.66, 2.9, 0.42, preenchimento=FUNDO_SUAVE if fnd == BRANCO else BRANCO, borda=LINHA, espessura=0.9)
        texto_em(badge, [(fmt, 12.5, TEXTO, True, 0)])
        frase(s, x + 0.2, 3.24, 2.9, 0.65, metrica, 27, cor_m, negrito=True)
        frase(s, x + 0.2, 4.02, 2.9, 0.36, l1, 13, TEXTO)
        frase(s, x + 0.2, 4.4, 2.9, 0.36, l2, 13, CINZA)

    for (label_top, label_bot, x_arr, cor_s) in [
        ("AWS Glue", "limpa + dedup", 4.14, CINZA),
        ("AWS Glue", "agrega", 8.40, LARANJA),
    ]:
        seta(s, x_arr, 3.42, x_arr + 0.78, 3.42, cor_s, espessura=2.25)
        frase(s, x_arr - 0.08, 3.04, 0.94, 0.32, label_top, 10.5, cor_s, negrito=True, alinhamento=PP_ALIGN.CENTER)
        frase(s, x_arr - 0.08, 3.56, 0.94, 0.42, label_bot, 10.5, CINZA, alinhamento=PP_ALIGN.CENTER)

    frase(s, 0.75, 5.42, 11.8, 0.3, "BASE DE INFRAESTRUTURA E GOVERNANÇA", 11, CINZA, negrito=True)
    for (tit, det), x in zip([
        ("Terraform", "módulo + workspace prod"),
        ("State remoto", "S3 + lock DynamoDB"),
        ("Glue Catalog", "schema no código, sem Crawler"),
        ("Consumo", "Lake Formation + Athena"),
    ], (0.75, 3.75, 6.75, 9.75)):
        bx = retangulo(s, x, 5.75, 2.85, 0.98, preenchimento=FUNDO_SUAVE, borda=LINHA, espessura=1.0)
        texto_em(bx, [(tit, 15, TEXTO, True, 0), (det, 12, CINZA, False, 3)])

    # SLIDE 4 — O QUE MUDOU NA LIMPEZA (funil visual Raw -> Trusted)
    s = deck.slide(
        "03 · Transformação de dados (Raw → Trusted)",
        f"Limpeza na prática: de {br(e['raw']['linhas'])} linhas para {br(tf_['linhas'])} itens",
        "1:30 a 2:05. Aqui mostramos exatamente o que o job Glue fez com as 305.645 linhas brutas. "
        "Primeiro padronizou sem perder registro: 18.223 categorias com grafia errada viraram 5 categorias limpas e "
        "12.387 datas DD/MM/AAAA foram convertidas. Depois removeu sujeira real: 6.720 linhas com preço/quantidade inválidos, "
        "6.096 duplicatas de item_id na carga diária e 1.429 linhas de um lote 10 dias atrasado (fora da janela de 3 dias), "
        "fechando 291.400 itens na carga diária. O backfill recuperou 1.417 itens válidos desse lote (12 eram duplicatas), "
        f"chegando a {br(tf_['linhas'])} itens únicos ({br(tf_['pedidos_distintos'])} pedidos). Cancelados ({br(tf_['pct_pedidos_cancelados'], 2)}%) "
        "continuam na trusted para auditoria, mas saem da receita na refined.",
    )
    # Coluna 1: Entrada
    card(s, 0.75, 1.85, 2.65, 3.85, br(e["raw"]["linhas"]), "linhas na raw",
         cor=TEXTO, tamanho=34, detalhe="63 CSVs · 28,9 MB", fundo=FUNDO_SUAVE, borda=LINHA)
    seta(s, 3.46, 3.78, 3.92, 3.78, CINZA, espessura=2.25)

    # Coluna 2: 3 blocos de transformação (o que o Glue faz)
    etapas_limpeza = [
        ("PADRONIZADAS (MANTIDAS)", "18.223 categorias (lower/trim)  ·  12.387 datas BR → ISO", TEXTO, FUNDO_SUAVE, LINHA),
        ("REMOVIDAS NA CARGA DIÁRIA", f"−{br(descartes)} inválidas  ·  −{br(cd['duplicatas_removidas'])} duplicatas  ·  −{br(cd['fora_da_janela'])} atrasadas (>3d)", LARANJA, BRANCO, LINHA),
        ("BACKFILL + REGRA DE NEGÓCIO", f"+{br(part['linhas_recuperadas_fora_da_janela'])} recuperadas (20/11)  ·  {br(tf_['pct_pedidos_cancelados'], 2)}% cancelados fora da receita", TEXTO, FUNDO_SUAVE, LINHA),
    ]
    for idx, (cab, corpo, cor_c, fnd, brd) in enumerate(etapas_limpeza):
        y_e = 1.85 + idx * 1.35
        retangulo(s, 3.98, y_e, 5.4, 1.15, preenchimento=fnd, borda=brd, espessura=1.25)
        frase(s, 4.2, y_e + 0.16, 4.95, 0.3, cab, 12, cor_c, negrito=True)
        frase(s, 4.16, y_e + 0.54, 5.06, 0.44, corpo, 13.5, TEXTO)

    seta(s, 9.44, 3.78, 9.9, 3.78, LARANJA, espessura=2.25)

    # Coluna 3: Saída Trusted
    card(s, 9.96, 1.85, 2.62, 3.85, br(tf_["linhas"]), "itens na trusted",
         cor=LARANJA, tamanho=34, detalhe=f"{br(tf_['pedidos_distintos'])} pedidos · 0 dup.",
         fundo=LARANJA_SUAVE, borda=LARANJA, espessura=1.75)

    # Barra de conta fechada
    conta = retangulo(s, 0.75, 6.02, 11.83, 0.62, preenchimento=FUNDO_SUAVE, borda=LINHA, espessura=1.0)
    texto_em(conta, [(
        f"Conta fechada:  {br(e['raw']['linhas'])}  −  {br(descartes)} inválidas  −  {br(cd['duplicatas_removidas'])} duplicatas  −  {br(cd['fora_da_janela'])} atrasadas  =  {br(cd['linhas_gravadas_neste_run'])} (diária)  +  {br(part['linhas_recuperadas_fora_da_janela'])} (backfill)  =  {br(tf_['linhas'])}",
        13, TEXTO, True, 0
    )])

    # SLIDE 5 — IDEMPOTÊNCIA E BACKFILL (reprocessar sem quebrar)
    s = deck.slide(
        "04 · Confiabilidade do pipeline",
        "Idempotência e backfill: reprocessar sem corromper dados",
        "2:05 a 2:40. Dois riscos clássicos em engenharia de dados: rodar o job duas vezes e receber dado atrasado. "
        f"Na esquerda, provamos idempotência com overwrite dinâmico + dedup por item_id: rodar a carga diária 2x gera "
        f"exatamente {br(cd['linhas_gravadas_neste_run'])} linhas nas duas execuções; na antiprova em modo append, dobraria para "
        f"{br(anti['linhas_apos_execucao_2'])}. Na direita, a janela automática de {e['janela_atraso_dias']} dias segura o lote de 20/11 "
        "(10 dias atrasado) para não entrar calado. O backfill pontual recupera só aquele dia: "
        f"{br(part['linhas_antes'])} → {br(part['linhas_depois'])} itens (+R$ 89.943,60), deixando "
        f"{part['particoes_com_arquivos_identicos_sha256']} de {part['particoes_total'] - 1} outras partições 100% intactas (SHA-256 / ETag idênticos).",
    )
    # Painel A: Idempotência
    retangulo(s, 0.75, 1.75, 5.7, 4.85, preenchimento=FUNDO_SUAVE, borda=LINHA, espessura=1.25)
    frase(s, 1.05, 1.98, 5.1, 0.32, "CENÁRIO A · REPROCESSAR A CARGA DIÁRIA", 12, CINZA, negrito=True)
    frase(s, 1.05, 2.38, 5.1, 0.48, "Rodar 2× dá o mesmo resultado", 20, TEXTO, negrito=True)
    card(s, 1.05, 3.05, 2.3, 1.55, br(cd["linhas_gravadas_neste_run"]), "1ª execução", tamanho=26, fundo=BRANCO, borda=LINHA)
    frase(s, 3.4, 3.6, 0.4, 0.45, "=", 28, LARANJA, negrito=True, alinhamento=PP_ALIGN.CENTER)
    card(s, 3.85, 3.05, 2.3, 1.55, br(cd["linhas_gravadas_neste_run"]), "2ª execução", tamanho=26, fundo=BRANCO, borda=LINHA)
    aviso_app = retangulo(s, 1.05, 4.88, 5.1, 0.62, preenchimento=BRANCO, borda=LINHA, espessura=1.0)
    texto_em(aviso_app, [(f"Antiprova em append: dobraria para {br(anti['linhas_apos_execucao_2'])} itens", 14, CINZA, False, 0)])
    frase(s, 1.05, 5.78, 5.1, 0.45, "Como: overwrite dinâmico + dedup por item_id", 13, TEXTO, negrito=True)

    # Painel B: Backfill
    retangulo(s, 6.85, 1.75, 5.73, 4.85, preenchimento=LARANJA_SUAVE, borda=LARANJA, espessura=1.75)
    frase(s, 7.15, 1.98, 5.1, 0.32, "CENÁRIO B · LOTE 10 DIAS ATRASADO (20/11)", 12, LARANJA, negrito=True)
    frase(s, 7.15, 2.38, 5.1, 0.48, "Backfill corrige só o dia afetado", 20, TEXTO, negrito=True)
    card(s, 7.15, 3.05, 2.3, 1.55, br(part["linhas_antes"]), "antes do backfill", tamanho=26, fundo=BRANCO, borda=LINHA)
    seta(s, 9.52, 3.82, 9.9, 3.82, LARANJA, espessura=2.25)
    card(s, 9.95, 3.05, 2.33, 1.55, br(part["linhas_depois"]), "após backfill", cor=LARANJA, tamanho=26,
         detalhe=f"+{br(part['linhas_recuperadas_fora_da_janela'])} itens", fundo=BRANCO, borda=LARANJA)
    prova_sha = retangulo(s, 7.15, 4.88, 5.13, 0.62, preenchimento=BRANCO, borda=LINHA, espessura=1.0)
    texto_em(prova_sha, [(
        f"{part['particoes_com_arquivos_identicos_sha256']}/{part['particoes_total'] - 1} outras partições intactas (SHA-256 idêntico)",
        13.5, TEXTO, True, 0
    )])
    frase(s, 7.15, 5.75, 5.13, 0.55, "Impacto: +R$ 89,9 mil recuperados na receita de 30 dias", 13, LARANJA, negrito=True)

    # SLIDE 6 — RESPOSTA AO NEGÓCIO (o resultado final na Refined)
    cats = [NOMES_CATEGORIA.get(l["categoria"], l["categoria"]) for l in resposta]
    receitas = [float(l["receita_30d"]) for l in resposta]
    eq = next(l for l in resposta if l["categoria"] == "equipamentos")
    med = next(l for l in resposta if l["categoria"] == "medicamentos")
    s = deck.slide(
        "05 · Resultado comercial (Refined)",
        "Resposta ao negócio: dermocosméticos lidera em receita",
        "2:40 a 3:10. Respondendo à pergunta de negócio nos últimos 30 dias (sem cancelados): "
        f"receita total de R$ {br(sum(receitas) / 1e6, 2)} mi, com dermocosméticos em 1º (R$ 3,11 mi). "
        f"Maior ticket por pedido é equipamentos (R$ {br(float(eq['ticket_medio_pedido']), 2)}). "
        f"Medicamentos tem mais pedidos ({br(med['pedidos_30d'])}), mas ticket de R$ {br(float(med['ticket_medio_pedido']), 2)}. "
        "Na AV1 o ticket era média por item (AVG), o que subestimava o valor em 8% a 26%; agora usamos SUM(receita)/COUNT(DISTINCT pedido_id). "
        "A mesma resposta exata sai da raw, da trusted e da refined.",
    )
    frase(s, 0.75, 1.56, 7.4, 0.36, f"Receita nos últimos 30 dias por categoria (total: R$ {br(sum(receitas) / 1e6, 2)} mi)", 15, CINZA, negrito=True)
    grafico_barras(
        s, 0.6, 1.92, 7.6, 4.45, cats, receitas,
        [f"R$ {br(v / 1e6, 2)} mi" for v in receitas],
        [LARANJA] + [CINZA_CLARO] * 4, maximo=max(receitas) * 1.32,
    )
    frase(s, 0.75, 6.45, 7.5, 0.35, "Mesma resposta exata nas 3 camadas (raw = trusted = refined) · cancelados excluídos", 12, CINZA)
    card(s, 8.6, 1.78, 4.0, 2.25, f"R$ {br(float(eq['ticket_medio_pedido']), 2)}", "maior ticket por pedido",
         cor=LARANJA, tamanho=38, detalhe="equipamentos", fundo=LARANJA_SUAVE, borda=LARANJA)
    card(s, 8.6, 4.28, 4.0, 2.25, "8% a 26%", "erro corrigido da AV1",
         tamanho=38, detalhe="antes media por item, agora por pedido", fundo=FUNDO_SUAVE, borda=LINHA)

    # SLIDE 7 — IMPACTO EM VOLUME E CUSTO (Athena real)
    s = deck.slide(
        "06 · Performance e custo",
        f"Por que transformar compensa: refined lê {br(reducao, 1)}x menos",
        "3:10 a 3:40. Medição real no Athena (DataScannedInBytes) para a mesma pergunta de 30 dias: "
        f"{br(by['raw'] / 1e6, 1)} MB na raw (CSV), {br(by['trusted'] / 1e6, 2)} MB na trusted (Parquet particionado, 35,2x menor) "
        f"e {br(by['refined'])} bytes ({br(by['refined'] / 1e3, 1)} KB) na refined — {br(reducao, 1)}x menos dados, respondendo em 735 ms. "
        "Três ganhos somados: formato colunar Parquet, poda de 30 das 60 partições e pré-agregação na refined. "
        "A meta de 128 KiB declarada no Terraform foi cumprida com folga (19x abaixo), e o workgroup negocio bloqueia consultas acima de 10 MiB.",
    )
    frase(s, 0.75, 1.56, 7.5, 0.36, "Volume lido no Athena para a mesma consulta de 30 dias", 15, CINZA, negrito=True)
    grafico_barras(
        s, 0.6, 1.92, 7.6, 4.35,
        ["raw (CSV)", "trusted (Parquet)", "refined (Parquet)"],
        [by["raw"], by["trusted"], by["refined"]],
        [f"{br(by['raw'] / 1e6, 1)} MB", f"{br(by['trusted'] / 1e6, 2)} MB (35,2x)", f"{br(by['refined'] / 1e3, 1)} KB"],
        [CINZA_CLARO, CINZA_CLARO, LARANJA], maximo=by["raw"] * 1.38,
    )
    frase(
        s, 0.75, 6.42, 7.8, 0.35,
        f"Fonte: {dados['fonte_bytes']} · armazenamento CSV {br(cl['armazenamento']['raw_csv_bytes'] / 2**20, 1)} MiB → Parquet {br(cl['armazenamento']['trusted_parquet_bytes'] / 2**20, 1)} MiB",
        12, CINZA,
    )
    card(s, 8.6, 1.78, 4.0, 2.25, f"{br(reducao, 1)}x", "menos bytes lidos",
         cor=LARANJA, tamanho=42, detalhe=f"28,9 MB → {br(by['refined'])} B · 735 ms",
         fundo=LARANJA_SUAVE, borda=LARANJA)
    card(s, 8.6, 4.28, 4.0, 2.25, "≤ 128 KiB", "meta no Terraform cumprida",
         tamanho=36, detalhe="workgroup negócio trava em 10 MiB", fundo=FUNDO_SUAVE, borda=LINHA)

    # SLIDE 8 — GOVERNANÇA (Lake Formation)
    s = deck.slide(
        "07 · Governança e privacidade",
        "Lake Formation: cada perfil vê só a camada necessária",
        "3:40 a 4:05. Revogamos IAM_ALLOWED_PRINCIPALS nos 3 databases e registramos os buckets no Lake Formation: "
        "sem permissão explícita, ninguém lê nada. Engenharia lê todas as camadas (teto 1 GiB); analista lê trusted "
        "com a coluna pessoal cliente_id bloqueada (excluded_column_names) e refined (teto 100 MiB); negócio lê só a "
        "refined (teto 10 MiB). O verifica.sh assume os três papéis na AWS e comprova tanto os acessos permitidos quanto os negados.",
    )

    def estilo_gov(i, j, valor):
        if i == 0:
            return 16, CINZA, True, PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER
        cor = LARANJA if valor == "sem cliente_id" else (CINZA_CLARO if valor == "negado" else TEXTO)
        return 19, cor, j == 0 or valor == "sem cliente_id", PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER

    tabela_limpa(s, 0.75, 1.85, 11.83, [2.53, 2.25, 2.75, 2.25, 2.05], [
        ("Perfil IAM", "raw", "trusted", "refined", "Teto Athena"),
        ("engenharia", "lê", "lê", "lê", "1 GiB"),
        ("analista", "negado", "sem cliente_id", "lê", "100 MiB"),
        ("negocio", "negado", "negado", "lê", "10 MiB"),
    ], 0.92, estilo_gov)
    rod_gov = retangulo(s, 0.75, 5.85, 11.83, 0.65, preenchimento=FUNDO_SUAVE, borda=LINHA, espessura=1.0)
    texto_em(rod_gov, [("IAM_ALLOWED_PRINCIPALS revogado  ·  acesso permitido e negado provados automaticamente no verifica.sh", 14, TEXTO, True, 0)])

    # SLIDE 9 — EXECUÇÃO REAL NA AWS (prova do apply ao destroy)
    notas_demo = (
        "4:05 a 4:35. Tudo foi provado em execução real na AWS (02/12/2026), do apply ao destroy, usando um único script "
        "automatizado (não rodamos ao vivo porque o ciclo completo leva ~25 min; todas as saídas estão em evidencias/aws/). "
    )
    if real:
        notas_demo += (
            f"Apply criou {rc['apply']} recursos no workspace prod + {rc['boot_apply']} do bootstrap. "
            f"Consulta da refined como negocio leu {br(by['refined'])} B (US$ 0,0000524, mínimo de 10 MB do Athena). "
            f"verifica.sh fechou {dados['resultado_aws'][0]}/{int(dados['resultado_aws'][0]) + int(dados['resultado_aws'][1])} PASSA "
            f"(incluindo acesso negado real). Destroy removeu {rc['destroy']}/{rc['apply']} + {rc['boot_destroy']} do bootstrap "
            "com 0 órfãos no --pos-destroy. Rodamos em conta alternativa (sufixo -298003) porque a conta da turma estava fora do ar."
        )
    s = deck.slide("08 · Evidência na nuvem", "Execução real na AWS: do apply ao destroy com 0 órfãos", notas_demo)

    passos = [
        ("1. APPLY", f"{rc['apply']} + {rc['boot_apply']}" if real else "—", "recursos criados", "workspace prod + bootstrap", FUNDO_SUAVE, LINHA, TEXTO),
        ("2. PIPELINE", f"{br(by['refined'])} B" if real else "—", "Athena real", "US$ 0,0000524 · 735 ms", FUNDO_SUAVE, LINHA, TEXTO),
        ("3. VALIDAÇÃO", f"{dados['resultado_aws'][0]}/{int(dados['resultado_aws'][0]) + int(dados['resultado_aws'][1])}" if real else "—",
         "verifica.sh PASSA", "acessos negados provados", LARANJA_SUAVE, LARANJA, LARANJA),
        ("4. DESTROY", f"{rc['destroy']}/{rc['apply']} + {rc['boot_destroy']}" if real else "—", "limpeza total",
         "0 órfãos no pós-destroy" if dados["pos_destroy_ok"] else "verificar", FUNDO_SUAVE, LINHA, TEXTO),
    ]
    xs = (0.75, 3.8, 6.85, 9.9)
    for (etapa, val, rot, det, fnd, brd, cor_v), x in zip(passos, xs):
        retangulo(s, x, 1.85, 2.68, 3.55, preenchimento=fnd, borda=brd, espessura=1.75 if brd == LARANJA else 1.25)
        frase(s, x + 0.16, 2.05, 2.36, 0.3, etapa, 12, cor_v if cor_v == LARANJA else CINZA, negrito=True, alinhamento=PP_ALIGN.CENTER)
        frase(s, x + 0.12, 2.65, 2.44, 0.75, val, 34, cor_v, negrito=True, alinhamento=PP_ALIGN.CENTER)
        frase(s, x + 0.12, 3.65, 2.44, 0.4, rot, 16, TEXTO, negrito=True, alinhamento=PP_ALIGN.CENTER)
        frase(s, x + 0.12, 4.15, 2.44, 0.55, det, 13, CINZA, alinhamento=PP_ALIGN.CENTER)
    for x_a in (3.46, 6.51, 9.56):
        seta(s, x_a, 3.62, x_a + 0.31, 3.62, CINZA, espessura=2.0)

    barra_cmd = retangulo(s, 0.75, 5.82, 11.83, 0.72, preenchimento=TEXTO)
    frase(s, 1.0, 5.98, 7.7, 0.4, "$ ./parte-2/executar-tudo-e-coletar-evidencias.sh", 15, BRANCO, fonte="Courier New")
    frase(s, 8.7, 6.0, 3.6, 0.38, "evidencias/aws/ · 02/12/2026", 13, CINZA_CLARO, alinhamento=PP_ALIGN.RIGHT)

    # SLIDE 10 — RESUMO DAS DECISÕES TÉCNICAS
    s = deck.slide(
        "09 · Fechamento",
        "Resumo: cada decisão técnica com número medido",
        "4:35 a 5:00. Fechamento rápido conectando todas as escolhas de engenharia aos números reais medidos e documentados "
        "no DECISOES.md: grão (292.817 itens → 300 linhas), chave item_id (6.096 duplicatas removidas), partição por dia do "
        "pedido (30 de 60 lidas), Parquet Snappy (5,8x menor em disco), meta de custo cumprida (6.764 B) e janela de 3 dias "
        "com backfill auditado (+1.417 itens recuperados). Obrigado!",
    )

    def estilo_dec(i, j, valor):
        if i == 0:
            return 16, CINZA, True, PP_ALIGN.LEFT
        cor = LARANJA if (i == 5 and j == 2) else TEXTO
        return 18, cor, j != 1, PP_ALIGN.LEFT

    tabela_limpa(s, 0.75, 1.72, 11.83, [2.35, 5.18, 4.3], [
        ("Decisão", "Escolha de engenharia", "Impacto medido"),
        ("Grão", "Item (trusted) → categoria × dia (refined)", f"{br(tf_['linhas'])} → 300 linhas"),
        ("Chave", "item_id (dedup) · pedido_id (ticket)", f"{br(cd['duplicatas_removidas'])} duplicatas removidas"),
        ("Partição", "dt = dia do pedido + partition projection", "30 de 60 partições lidas"),
        ("Formato", "Parquet Snappy com decimal", f"{br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x menor que CSV"),
        ("Custo", "Meta ≤ 128 KiB declarada no Terraform", f"{br(by['refined'])} B ({br(reducao, 1)}x menos)"),
        ("Atraso", "Janela 3 dias + backfill pontual", f"+{br(part['linhas_recuperadas_fora_da_janela'])} itens (59/59 intactas)"),
    ], 0.70, estilo_dec)
    return deck.prs


def main():
    dados = numeros()
    prs = construir(dados)
    prs.save(PPTX)
    print(f"gerado {PPTX.relative_to(RAIZ)} ({len(prs.slides)} slides)")
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("soffice não encontrado: converta o .pptx para PDF manualmente", file=sys.stderr)
        return 1
    subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(AQUI), str(PPTX)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    (AQUI / PPTX.with_suffix(".pdf").name).replace(PDF)
    print(f"gerado {PDF.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
