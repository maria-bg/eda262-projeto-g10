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

LARANJA = RGBColor(0xE8, 0x5A, 0x24)
TEXTO = RGBColor(0x1E, 0x20, 0x24)
SUBTEXTO = RGBColor(0x4B, 0x51, 0x5A)
CINZA = RGBColor(0x76, 0x7C, 0x85)
CINZA_CLARO = RGBColor(0xC2, 0xC6, 0xCC)
LINHA = RGBColor(0xE2, 0xE5, 0xEA)
FUNDO_LEVE = RGBColor(0xF6, 0xF7, 0xF9)
BRANCO = RGBColor(0xFF, 0xFF, 0xFF)
FONTE = "Arial"
NOMES_CATEGORIA = {"dermocosmeticos": "Dermocosméticos", "equipamentos": "Equipamentos",
                   "vitaminas": "Vitaminas", "medicamentos": "Medicamentos", "higiene": "Higiene"}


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
    else:
        bytes_consulta = {c: custo_local[f"consulta_{c}"]["bytes"] for c in ("raw", "trusted", "refined")}
    return {
        "esperado": esperado, "custo_local": custo_local, "particoes": particoes, "antiprova": antiprova,
        "resultado_aws": resultado_aws[-1] if resultado_aws else None,
        "recursos": recursos, "pos_destroy_ok": pos_ok, "bytes": bytes_consulta,
    }


def sem_efeitos(forma):
    for estilo in forma._element.findall(qn("p:style")):
        forma._element.remove(estilo)


def estilo_run(run, tamanho, cor=TEXTO, negrito=False, fonte=FONTE):
    run.font.name = fonte
    run.font.size = Pt(tamanho)
    run.font.bold = negrito
    run.font.color.rgb = cor


def caixa(slide, x, y, w, h, ancora=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = ancora
    tf.margin_left = tf.margin_right = Inches(0.03)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    return tf


def texto(slide, x, y, w, h, conteudo, tamanho, cor=TEXTO, negrito=False, alinhamento=PP_ALIGN.LEFT, fonte=FONTE, ancora=MSO_ANCHOR.TOP):
    tf = caixa(slide, x, y, w, h, ancora=ancora)
    p = tf.paragraphs[0]
    p.alignment = alinhamento
    estilo_run(p.add_run(), tamanho, cor, negrito, fonte)
    p.runs[-1].text = conteudo
    return tf


def texto_rico(slide, x, y, w, h, paragrafos, tamanho=16, cor=SUBTEXTO, cor_destaque=TEXTO, espaco=10):
    tf = caixa(slide, x, y, w, h)
    for idx, linha in enumerate(paragrafos):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(espaco)
        for i, parte in enumerate(re.split(r"\*\*", linha)):
            if parte:
                estilo_run(p.add_run(), tamanho, cor_destaque if i % 2 else cor, negrito=bool(i % 2))
                p.runs[-1].text = parte
    return tf


def barra(slide, x, y, w, h, cor):
    f = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    f.fill.solid()
    f.fill.fore_color.rgb = cor
    f.line.fill.background()
    sem_efeitos(f)
    return f


def linha(slide, x1, y1, x2, y2, cor=LINHA, espessura=1.0):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = cor
    c.line.width = Pt(espessura)
    sem_efeitos(c)
    return c


def seta(slide, x1, y1, x2, y2, cor=CINZA, espessura=1.75):
    c = linha(slide, x1, y1, x2, y2, cor=cor, espessura=espessura)
    ln = c.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return c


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
    plot.gap_width = 58
    plot.vary_by_categories = False
    eixo_cat = ch.category_axis
    eixo_cat.reverse_order = True
    eixo_cat.format.line.color.rgb = LINHA
    eixo_cat.has_major_gridlines = False
    eixo_cat.tick_labels.font.size = Pt(14)
    eixo_cat.tick_labels.font.color.rgb = TEXTO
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


def borda_inferior_celula(celula, cor_hex="E2E5EA", pt=1):
    tcPr = celula._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        for old in tcPr.findall(qn(tag)):
            tcPr.remove(old)
    for tag in ("a:lnL", "a:lnR", "a:lnT"):
        ln = tcPr.makeelement(qn(tag), {"w": "0"})
        ln.append(ln.makeelement(qn("a:noFill"), {}))
        tcPr.append(ln)
    lnB = tcPr.makeelement(qn("a:lnB"), {"w": str(int(pt * 12700))})
    sf = lnB.makeelement(qn("a:solidFill"), {})
    sf.append(sf.makeelement(qn("a:srgbClr"), {"val": cor_hex}))
    lnB.append(sf)
    tcPr.append(lnB)


def tabela_editorial(slide, x, y, w, larguras, linhas, altura_linha, estilo):
    tbl = slide.shapes.add_table(
        len(linhas), len(larguras), Inches(x), Inches(y), Inches(w), Inches(altura_linha * len(linhas))
    ).table
    for j, larg in enumerate(larguras):
        tbl.columns[j].width = Inches(larg)
    for i, row in enumerate(linhas):
        tbl.rows[i].height = Inches(altura_linha)
        for j, val in enumerate(row):
            c = tbl.cell(i, j)
            c.fill.solid()
            c.fill.fore_color.rgb = BRANCO
            borda_inferior_celula(c, "1E2024" if i == 0 else "E2E5EA", 1.5 if i == 0 else 0.75)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = Inches(0.12 if j > 0 else 0.04)
            c.margin_right = Inches(0.08)
            p = c.text_frame.paragraphs[0]
            tam, cor, neg, ali = estilo(i, j, val)
            p.alignment = ali
            estilo_run(p.add_run(), tam, cor, neg)
            p.runs[-1].text = val
    tbl.first_row = False
    tbl.horz_banding = False
    return tbl


class Deck:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width = Inches(13.333)
        self.prs.slide_height = Inches(7.5)
        self.n = 0

    def capa(self, notas):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        s.notes_slide.notes_text_frame.text = notas
        return s

    def slide(self, titulo, subtitulo, notas):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        barra(s, 0.75, 0.56, 0.08, 0.44, LARANJA)
        texto(s, 0.98, 0.48, 11.5, 0.6, titulo, 28, TEXTO, negrito=True, ancora=MSO_ANCHOR.MIDDLE)
        if subtitulo:
            texto(s, 0.98, 1.08, 11.5, 0.42, subtitulo, 15, CINZA)
        linha(s, 0.75, 1.58, 12.58, 1.58, LINHA, 1.0)
        texto(s, 0.75, 6.96, 8.5, 0.3, "Grupo 10  |  Engenharia de Dados (2026.2)", 11, CINZA)
        texto(s, 11.6, 6.96, 0.98, 0.3, f"{self.n}", 11, CINZA, alinhamento=PP_ALIGN.RIGHT)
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

    # 1. CAPA — limpa, editorial, sem caixas/pilulas de IA
    s = deck.capa(
        "0:00 a 0:15. Somos o Grupo 10. Construímos um Data Lake em três camadas na AWS para uma farmácia online, "
        "transformando vendas que chegam em CSV bruto até a resposta comercial sobre receita e ticket médio."
    )
    barra(s, 0.85, 1.85, 0.12, 3.65, LARANJA)
    texto(s, 1.35, 1.82, 10.8, 0.4, "ENGENHARIA DE DADOS  |  PARTE 2 (AV2)", 13, CINZA, negrito=True)
    texto(s, 1.35, 2.38, 10.8, 1.05, "Data Lake de Farmácia Online", 48, TEXTO, negrito=True)
    texto(s, 1.35, 3.55, 10.5, 0.95, "Como transformamos dados brutos de vendas em respostas\nconfiáveis e baratas na AWS", 23, SUBTEXTO)
    texto(s, 1.35, 5.05, 10.8, 0.4, "Grupo 10  |  CESAR School  |  Prof. Carlos Diego  |  02/12/2026", 15, CINZA)

    # 2. O CENÁRIO E A PERGUNTA — editorial limpo em duas colunas
    s = deck.slide(
        "O cenário e a pergunta do projeto",
        "Antes de falar de AWS, o que entra no sistema e o que o negócio precisa responder",
        "0:15 a 0:45. Todo dia chegam arquivos CSV de vendas de uma farmácia online. Geramos 60 dias de dados "
        f"(seed {e['seed']}, {br(e['raw']['linhas'])} linhas em {e['raw']['arquivos']} arquivos, 28,9 MB) com erros reais "
        "de produção: categorias escritas de formas diferentes, datas brasileiras, preços/quantidades inválidos, "
        "reenvio de arquivo gerando duplicatas e um lote atrasado 10 dias. Nosso objetivo é transformar esses dados "
        "para responder receita e ticket médio por categoria nos últimos 30 dias com data fixa (30/11/2026), "
        "lendo poucos kilobytes no Athena e respeitando controle de acesso por perfil.",
    )
    texto(s, 0.75, 1.95, 5.4, 0.35, "O QUE CHEGA TODO DIA", 12, CINZA, negrito=True)
    texto(s, 0.75, 2.36, 5.4, 0.55, f"{br(e['raw']['linhas'])} linhas em 63 CSVs", 26, TEXTO, negrito=True)
    texto(s, 0.75, 2.95, 5.4, 0.55, "60 dias de vendas (28,9 MB) simulando erros comuns de operação:", 15, SUBTEXTO)
    texto_rico(s, 0.75, 3.68, 5.4, 2.8, [
        "**18.223** categorias com grafias e espaços diferentes",
        "**12.387** datas no formato brasileiro (DD/MM/AAAA)",
        f"**{br(descartes)}** registros com preço ou quantidade inválidos",
        f"**{br(cd['duplicatas_removidas'])}** duplicatas por reenvio de arquivo",
        f"**{br(cd['fora_da_janela'])}** linhas chegando com 10 dias de atraso",
    ], tamanho=15.5, espaco=11)

    linha(s, 6.55, 1.95, 6.55, 6.45, LINHA, 1.0)

    texto(s, 7.05, 1.95, 5.5, 0.35, "A PERGUNTA DE NEGÓCIO", 12, LARANJA, negrito=True)
    barra(s, 7.05, 2.48, 0.08, 1.55, LARANJA)
    texto(
        s, 7.35, 2.42, 5.2, 1.75,
        "Qual categoria gerou mais receita e qual o ticket médio por pedido nos últimos 30 dias?",
        23, TEXTO, negrito=True,
    )
    texto_rico(s, 7.05, 4.45, 5.5, 2.1, [
        "**Data fixa (30/11/2026):** mesmo resultado em qualquer dia, sem depender de CURRENT_DATE.",
        "**Leitura enxuta:** responder em poucos KB no Athena, não lendo o CSV inteiro.",
        "**Privacidade:** cada equipe acessa só o que precisa, sem expor cliente_id.",
    ], tamanho=14.5, espaco=12)

    # 3. COMO OS DADOS ATRAVESSAM O LAKE — 3 colunas abertas, limpas, sem caixas fechadas
    s = deck.slide(
        "Como os dados atravessam o lake",
        "Cada camada tem um papel claro na transformação do CSV bruto até a resposta final",
        "0:45 a 1:30. Toda a infraestrutura sobe com Terraform (módulo lake-farmacia, workspace prod, state remoto em S3 "
        "com lock no DynamoDB e catálogo sem Crawler). A raw guarda os CSVs exatamente como chegam. O primeiro job Glue "
        "limpa os erros, remove duplicatas e salva Parquet particionado por dia do pedido na trusted. O segundo job agrega "
        "por categoria e dia, retira cancelados e o campo cliente_id, criando a refined com 300 linhas prontas para consulta.",
    )
    camadas = [
        ("1. Raw", "Dados originais", f"{br(e['raw']['linhas'])} linhas", "CSV  |  28,9 MB na consulta",
         "Guarda os arquivos exatamente como chegaram, particionados por dia de chegada, para permitir reprocessamento.",
         CINZA_CLARO, TEXTO),
        ("2. Trusted", "Dados limpos e únicos", f"{br(tf_['linhas'])} itens", "Parquet  |  0,82 MB na consulta",
         "Corrige categorias e datas, descarta inválidos, remove duplicatas por item_id e particiona por dia do pedido.",
         TEXTO, TEXTO),
        ("3. Refined", "Tabela para o negócio", "300 linhas", "Parquet  |  6,8 KB na consulta",
         "Agrega receita e pedidos por categoria e dia, remove cancelados e exclui cliente_id. Lê 4.274x menos dados.",
         LARANJA, LARANJA),
    ]
    xs = (0.75, 4.95, 9.15)
    for (nome, papel, vol, fmt, desc, cor_topo, cor_num), x in zip(camadas, xs):
        barra(s, x, 1.98, 3.4, 0.09, cor_topo)
        texto(s, x, 2.22, 3.4, 0.45, nome, 22, TEXTO, negrito=True)
        texto(s, x, 2.66, 3.4, 0.32, papel, 14, CINZA)
        texto(s, x, 3.16, 3.4, 0.55, vol, 30, cor_num, negrito=True)
        texto(s, x, 3.74, 3.4, 0.35, fmt, 13.5, TEXTO, negrito=True)
        linha(s, x, 4.18, x + 3.4, 4.18, LINHA, 0.75)
        texto(s, x, 4.34, 3.4, 1.35, desc, 14, SUBTEXTO)

    for (x_s, acao) in ((4.24, "limpa"), (8.44, "agrega")):
        texto(s, x_s - 0.08, 2.98, 0.78, 0.28, "Glue", 11.5, CINZA, negrito=True, alinhamento=PP_ALIGN.CENTER)
        seta(s, x_s, 3.34, x_s + 0.62, 3.34, CINZA, 1.75)
        texto(s, x_s - 0.08, 3.46, 0.78, 0.28, acao, 11.5, CINZA, alinhamento=PP_ALIGN.CENTER)

    barra(s, 0.75, 5.95, 11.83, 0.68, FUNDO_LEVE)
    texto(
        s, 0.98, 6.13, 11.4, 0.35,
        "Infraestrutura em Terraform (workspace prod, state S3 + DynamoDB), catálogo sem Crawler, Lake Formation e Athena.",
        13.5, SUBTEXTO,
    )

    # 4. O QUE A LIMPEZA CORRIGE NA PRÁTICA — explicação humana + funil limpo
    s = deck.slide(
        "O que a limpeza corrige na prática",
        "Como o pipeline transforma 305.645 linhas brutas em 292.817 itens confiáveis na trusted",
        "1:30 a 2:05. Na AV1 o CSV bruto ia direto para a trusted. Agora o job Glue aplica quatro passos auditáveis: "
        "padroniza 18.223 categorias e 12.387 datas sem perder vendas válidas; descarta 6.720 linhas com preço ou quantidade "
        "inválidos; elimina 6.096 duplicatas por item_id mantendo a primeira chegada; e separa 1.429 linhas atrasadas acima "
        "de 3 dias para backfill explícito (+1.417 válidas recuperadas). Os pedidos cancelados (7,97%) permanecem na trusted "
        "para auditoria, mas não entram na receita da refined.",
    )
    texto_rico(s, 0.75, 1.98, 7.35, 3.9, [
        "**Padronização sem perda:** 18.223 categorias unificadas (lower/trim) e 12.387 datas brasileiras convertidas para o padrão ISO.",
        f"**Descartes de qualidade:** {br(descartes)} linhas removidas por preço ou quantidade inválidos.",
        f"**Remoção de duplicatas:** {br(cd['duplicatas_removidas'])} repetições de item_id eliminadas, preservando a primeira chegada.",
        f"**Atrasos e cancelados:** {br(cd['fora_da_janela'])} linhas com mais de 3 dias de atraso ficam para o backfill (+{br(part['linhas_recuperadas_fora_da_janela'])} válidas recuperadas); {br(tf_['pct_pedidos_cancelados'], 2)}% de cancelados saem da receita.",
    ], tamanho=16, espaco=16)

    linha(s, 8.45, 1.98, 8.45, 5.75, LINHA, 1.0)

    # Funil tipográfico limpo à direita
    texto(s, 8.85, 2.02, 3.7, 0.32, "ENTRADA (RAW)", 12, CINZA, negrito=True)
    texto(s, 8.85, 2.38, 3.7, 0.65, br(e["raw"]["linhas"]), 38, TEXTO, negrito=True)
    texto(s, 8.85, 3.04, 3.7, 0.32, "linhas brutas em 63 CSVs", 14, CINZA)

    seta(s, 10.45, 3.5, 10.45, 4.02, LARANJA, 2.0)

    texto(s, 8.85, 4.18, 3.7, 0.32, "SAÍDA LIMPA (TRUSTED)", 12, LARANJA, negrito=True)
    texto(s, 8.85, 4.54, 3.7, 0.65, br(tf_["linhas"]), 38, LARANJA, negrito=True)
    texto(s, 8.85, 5.2, 3.7, 0.55, f"itens únicos ({br(tf_['pedidos_distintos'])} pedidos)\n0 duplicatas por item_id", 14, SUBTEXTO)

    barra(s, 0.75, 6.02, 11.83, 0.6, FUNDO_LEVE)
    texto(
        s, 0.98, 6.18, 11.4, 0.32,
        f"Conta fechada:  {br(e['raw']['linhas'])}  −  {br(descartes)} inválidas  −  {br(cd['duplicatas_removidas'])} duplicatas  −  {br(cd['fora_da_janela'])} atrasadas  =  {br(cd['linhas_gravadas_neste_run'])} (diária)  +  {br(part['linhas_recuperadas_fora_da_janela'])} (backfill)  =  {br(tf_['linhas'])}",
        13, TEXTO, negrito=True,
    )

    # 5. REPROCESSAMENTO E DADOS ATRASADOS — 2 colunas abertas com números limpos
    s = deck.slide(
        "Reprocessamento e dados atrasados",
        "Como o pipeline garante que rodar de novo não duplica dados e que atrasos são corrigidos sem efeito colateral",
        "2:05 a 2:40. Dois testes práticos de confiabilidade. Primeiro, idempotência: com overwrite dinâmico de partições "
        f"e dedup por item_id, rodar a carga diária duas vezes gera exatamente {br(cd['linhas_gravadas_neste_run'])} itens nas duas "
        f"execuções; se usássemos append, dobraria para {br(anti['linhas_apos_execucao_2'])}. Segundo, backfill: a janela de "
        f"{e['janela_atraso_dias']} dias segura o lote de 20/11 (10 dias atrasado) para não entrar sem auditoria. O backfill "
        f"pontual atualiza só o dia 20/11 ({br(part['linhas_antes'])} para {br(part['linhas_depois'])} itens, +R$ 89,9 mil na receita) "
        f"e mantém as outras {part['particoes_com_arquivos_identicos_sha256']} partições idênticas no SHA-256 e ETag.",
    )
    # Coluna esquerda
    barra(s, 0.75, 1.95, 5.45, 0.08, TEXTO)
    texto(s, 0.75, 2.2, 5.45, 0.45, "Idempotência na carga diária", 21, TEXTO, negrito=True)
    texto(s, 0.75, 2.7, 5.45, 0.72, "Usamos overwrite dinâmico de partição e deduplicação por item_id. Reexecutar o job nunca multiplica registros.", 14.5, SUBTEXTO)

    texto(s, 0.75, 3.7, 2.4, 0.3, "1ª execução", 13, CINZA)
    texto(s, 0.75, 4.02, 2.4, 0.6, br(cd["linhas_gravadas_neste_run"]), 32, TEXTO, negrito=True)
    texto(s, 3.15, 4.08, 0.45, 0.5, "=", 28, LARANJA, negrito=True, alinhamento=PP_ALIGN.CENTER)
    texto(s, 3.65, 3.7, 2.5, 0.3, "2ª execução", 13, CINZA)
    texto(s, 3.65, 4.02, 2.5, 0.6, br(cd["linhas_gravadas_neste_run"]), 32, TEXTO, negrito=True)

    linha(s, 0.75, 4.95, 6.2, 4.95, LINHA, 0.75)
    texto_rico(s, 0.75, 5.15, 5.45, 1.1, [
        f"**Antiprova em modo append:** sem overwrite, a segunda execução dobraria a tabela para **{br(anti['linhas_apos_execucao_2'])} itens**.",
    ], tamanho=14.5, espaco=6)

    linha(s, 6.65, 1.95, 6.65, 6.4, LINHA, 1.0)

    # Coluna direita
    barra(s, 7.1, 1.95, 5.48, 0.08, LARANJA)
    texto(s, 7.1, 2.2, 5.48, 0.45, "Backfill do lote atrasado (20/11)", 21, TEXTO, negrito=True)
    texto(s, 7.1, 2.7, 5.48, 0.72, "A janela automática de 3 dias barra dados muito antigos; o backfill reprocessa apenas a data afetada.", 14.5, SUBTEXTO)

    texto(s, 7.1, 3.7, 2.2, 0.3, "Antes", 13, CINZA)
    texto(s, 7.1, 4.02, 2.2, 0.6, br(part["linhas_antes"]), 32, TEXTO, negrito=True)
    seta(s, 9.3, 4.35, 9.8, 4.35, LARANJA, 2.0)
    texto(s, 10.0, 3.7, 2.5, 0.3, "Após backfill", 13, LARANJA, negrito=True)
    texto(s, 10.0, 4.02, 2.5, 0.6, br(part["linhas_depois"]), 32, LARANJA, negrito=True)

    linha(s, 7.1, 4.95, 12.58, 4.95, LINHA, 0.75)
    texto_rico(s, 7.1, 5.15, 5.48, 1.25, [
        f"**+{br(part['linhas_recuperadas_fora_da_janela'])} itens recuperados** (+R$ 89,9 mil na receita de 30 dias).",
        f"**{part['particoes_com_arquivos_identicos_sha256']} de {part['particoes_total'] - 1} partições intactas**, provado por SHA-256 e ETag idênticos.",
    ], tamanho=14.5, espaco=8)

    # 6. O QUE OS DADOS RESPONDEM AO NEGÓCIO — gráfico limpo + texto editorial
    cats = [NOMES_CATEGORIA.get(l["categoria"], l["categoria"]) for l in resposta]
    receitas = [float(l["receita_30d"]) for l in resposta]
    eq = next(l for l in resposta if l["categoria"] == "equipamentos")
    med = next(l for l in resposta if l["categoria"] == "medicamentos")
    s = deck.slide(
        "O que os dados respondem ao negócio",
        f"Receita dos últimos 30 dias (01/11 a 30/11/2026) sem pedidos cancelados: R$ {br(sum(receitas) / 1e6, 2)} milhões no total",
        "2:40 a 3:10. Com os dados limpos e agregados na refined, respondemos a pergunta comercial: dermocosméticos lidera "
        f"em receita (R$ 3,11 mi), enquanto equipamentos tem o maior ticket médio por pedido (R$ {br(float(eq['ticket_medio_pedido']), 2)}). "
        f"Medicamentos tem o maior volume de pedidos ({br(med['pedidos_30d'])}), mas ticket de R$ {br(float(med['ticket_medio_pedido']), 2)}. "
        "Corrigimos um erro importante da AV1: antes fazíamos média por item, o que reduzia o ticket em 8% a 26%. "
        "Validamos que raw, trusted e refined chegam exatamente nos mesmos números.",
    )
    grafico_barras(
        s, 0.55, 1.85, 7.65, 4.45, cats, receitas,
        [f"R$ {br(v / 1e6, 2)} mi" for v in receitas],
        [LARANJA] + [CINZA_CLARO] * 4, maximo=max(receitas) * 1.32,
    )
    texto(s, 0.75, 6.4, 7.4, 0.35, "Os mesmos valores foram validados nas três camadas (raw, trusted e refined).", 12.5, CINZA)

    linha(s, 8.5, 1.95, 8.5, 6.25, LINHA, 1.0)
    texto(s, 8.9, 1.98, 3.65, 0.32, "MAIOR TICKET POR PEDIDO", 12, LARANJA, negrito=True)
    texto(s, 8.9, 2.34, 3.65, 0.65, f"R$ {br(float(eq['ticket_medio_pedido']), 2)}", 38, LARANJA, negrito=True)
    texto(s, 8.9, 3.04, 3.65, 0.65, "Equipamentos lidera em ticket médio, com menos pedidos porém itens mais caros.", 14, SUBTEXTO)

    linha(s, 8.9, 3.98, 12.55, 3.98, LINHA, 0.75)
    texto(s, 8.9, 4.2, 3.65, 0.32, "CORREÇÃO EM RELAÇÃO À AV1", 12, CINZA, negrito=True)
    texto(s, 8.9, 4.56, 3.65, 0.6, "8% a 26% menor", 30, TEXTO, negrito=True)
    texto(s, 8.9, 5.22, 3.65, 1.0, "Na AV1 o ticket era calculado por item. Agora dividimos a receita total pelo número de pedidos distintos.", 14, SUBTEXTO)

    # 7. QUANTO ECONOMIZAMOS EM LEITURA — gráfico limpo + texto editorial
    s = deck.slide(
        "Quanto economizamos em leitura",
        "Mesma consulta de 30 dias executada no AWS Athena sobre cada camada do lake",
        "3:10 a 3:40. Medição real no Athena (DataScannedInBytes): na raw em CSV, a consulta lê 28,9 MB. Na trusted em "
        f"Parquet particionado por dia do pedido, cai para {br(by['trusted'] / 1e6, 2)} MB (35,2x menos). Na refined já "
        f"agregada, lê apenas {br(by['refined'])} bytes ({br(by['refined'] / 1e3, 1)} KB) em 735 ms — {br(reducao, 1)}x menos "
        "dados. A meta de 128 KiB declarada no Terraform foi cumprida com folga, e o workgroup do perfil negócio trava em 10 MiB.",
    )
    grafico_barras(
        s, 0.55, 1.85, 7.65, 4.35,
        ["raw (CSV)", "trusted (Parquet)", "refined (Parquet)"],
        [by["raw"], by["trusted"], by["refined"]],
        [f"{br(by['raw'] / 1e6, 1)} MB", f"{br(by['trusted'] / 1e6, 2)} MB", f"{br(by['refined'] / 1e3, 1)} KB"],
        [CINZA_CLARO, CINZA_CLARO, LARANJA], maximo=by["raw"] * 1.32,
    )
    texto(
        s, 0.75, 6.38, 7.6, 0.35,
        f"Medido no Athena real (DataScannedInBytes). Em disco: CSV {br(cl['armazenamento']['raw_csv_bytes'] / 2**20, 1)} MiB virou Parquet {br(cl['armazenamento']['trusted_parquet_bytes'] / 2**20, 1)} MiB.",
        12.5, CINZA,
    )

    linha(s, 8.5, 1.95, 8.5, 6.25, LINHA, 1.0)
    texto(s, 8.9, 1.98, 3.65, 0.32, "REDUÇÃO DE LEITURA", 12, LARANJA, negrito=True)
    texto(s, 8.9, 2.34, 3.7, 0.6, f"{br(reducao, 1)}x menos", 30, LARANJA, negrito=True)
    texto(s, 8.9, 3.04, 3.65, 0.75, f"De 28,9 MB na raw para {br(by['refined'])} bytes na refined (resposta em 735 ms).", 14, SUBTEXTO)

    linha(s, 8.9, 4.02, 12.55, 4.02, LINHA, 0.75)
    texto(s, 8.9, 4.22, 3.65, 0.32, "POR QUE CAIU TANTO", 12, CINZA, negrito=True)
    texto_rico(s, 8.9, 4.58, 3.65, 1.85, [
        "**Parquet colunar** lê só as colunas usadas.",
        "**Partição por data** lê 30 de 60 dias.",
        "**Meta ≤ 128 KiB** validada no Terraform e teto de 10 MiB no perfil negócio.",
    ], tamanho=14, espaco=8)

    # 8. QUEM PODE ACESSAR CADA CAMADA — tabela editorial limpa
    s = deck.slide(
        "Quem pode acessar cada camada",
        "Revogamos o acesso padrão no Lake Formation para restringir tabelas, colunas pessoais e volume de consulta",
        "3:40 a 4:05. Revogamos IAM_ALLOWED_PRINCIPALS nos 3 databases e registramos os buckets no Lake Formation. "
        "Engenharia lê todas as camadas (limite 1 GiB). Analista lê trusted sem o campo pessoal cliente_id e refined "
        "(limite 100 MiB). Negócio acessa apenas a refined (limite 10 MiB). O script verifica.sh assume cada papel IAM "
        "na AWS e comprova tanto as consultas permitidas quanto os bloqueios.",
    )

    def estilo_gov(i, j, val):
        if i == 0:
            return 14, CINZA, True, PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER
        cor = LARANJA if val == "sem cliente_id" else (CINZA_CLARO if val == "negado" else TEXTO)
        return 19, cor, j == 0 or val == "sem cliente_id", PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER

    tabela_editorial(s, 0.75, 2.0, 11.83, [2.63, 2.2, 2.8, 2.2, 2.0], [
        ("PERFIL IAM", "RAW", "TRUSTED", "REFINED", "TETO NO ATHENA"),
        ("engenharia", "lê", "lê", "lê", "1 GiB"),
        ("analista", "negado", "sem cliente_id", "lê", "100 MiB"),
        ("negocio", "negado", "negado", "lê", "10 MiB"),
    ], 0.92, estilo_gov)

    barra(s, 0.75, 5.95, 11.83, 0.65, FUNDO_LEVE)
    texto(
        s, 0.98, 6.12, 11.4, 0.35,
        "O verifica.sh assume cada perfil na AWS e prova na prática tanto os acessos permitidos quanto os bloqueios.",
        14, SUBTEXTO,
    )

    # 9. VALIDAÇÃO REAL NA AWS — 4 colunas abertas, sem caixas pesadas
    notas_aws = (
        "4:05 a 4:35. Executamos o ciclo completo na AWS em 02/12/2026 com um único script automatizado. Como leva cerca "
        "de 25 minutos, trazemos todas as saídas salvas em evidencias/aws/. "
    )
    if real:
        notas_aws += (
            f"O apply criou {rc['apply']} recursos no workspace prod e {rc['boot_apply']} do bootstrap. A consulta na refined "
            f"como negocio leu {br(by['refined'])} bytes (US$ 0,0000524, mínimo de 10 MB do Athena). O verifica.sh passou nos "
            f"{dados['resultado_aws'][0]} de {int(dados['resultado_aws'][0]) + int(dados['resultado_aws'][1])} critérios. "
            f"O destroy removeu tudo ({rc['destroy']}/{rc['apply']} + {rc['boot_destroy']}) com 0 órfãos no pós-destroy. "
            "Usamos conta alternativa (sufixo -298003 nos buckets) porque a conta da turma estava fora do ar."
        )
    s = deck.slide(
        "Validação real na AWS",
        "Todo o ciclo rodou em nuvem em 02/12/2026 com um único comando, da criação à limpeza completa",
        notas_aws,
    )
    etapas = [
        ("1. Infraestrutura", f"{rc['apply']} + {rc['boot_apply']}" if real else "—", "recursos criados no apply",
         "Workspace prod e backend remoto no bootstrap.", CINZA_CLARO, TEXTO),
        ("2. Consulta real", f"{br(by['refined'])} B" if real else "—", "lidos na refined",
         "Custo mínimo do Athena (US$ 0,0000524) em 735 ms.", CINZA_CLARO, TEXTO),
        ("3. Testes", f"{dados['resultado_aws'][0]} / {int(dados['resultado_aws'][0]) + int(dados['resultado_aws'][1])}" if real else "—",
         "critérios aprovados", "Qualidade, backfill, custo e acessos negados provados.", LARANJA, LARANJA),
        ("4. Destroy", "0 órfãos" if dados["pos_destroy_ok"] else "verificar",
         f"{rc['destroy']}/{rc['apply']} + {rc['boot_destroy']} removidos" if real else "—",
         "Confirmado pelo verifica.sh --pos-destroy.", CINZA_CLARO, TEXTO),
    ]
    for (tit, val, sub, desc, cor_b, cor_v), x in zip(etapas, (0.75, 3.78, 6.81, 9.84)):
        barra(s, x, 2.02, 2.74, 0.08, cor_b)
        texto(s, x, 2.25, 2.74, 0.35, tit, 14, CINZA, negrito=True)
        texto(s, x, 2.78, 2.74, 0.72, val, 36, cor_v, negrito=True)
        texto(s, x, 3.6, 2.74, 0.38, sub, 15, TEXTO, negrito=True)
        texto(s, x, 4.08, 2.74, 1.0, desc, 13.5, SUBTEXTO)

    barra(s, 0.75, 5.75, 11.83, 0.78, FUNDO_LEVE)
    texto(s, 1.0, 5.96, 7.6, 0.38, "$ ./parte-2/executar-tudo-e-coletar-evidencias.sh", 15, TEXTO, fonte="Courier New")
    texto(s, 8.6, 5.98, 3.75, 0.35, "Saídas gravadas em evidencias/aws/", 13.5, CINZA, alinhamento=PP_ALIGN.RIGHT)

    # 10. PRINCIPAIS DECISÕES DO PROJETO — fechamento limpo
    s = deck.slide(
        "Principais decisões do projeto",
        "Cada escolha técnica documentada no DECISOES.md com o número medido correspondente",
        "4:35 a 5:00. Fechamento resumindo as seis decisões de engenharia do projeto, todas justificadas com números reais "
        "no DECISOES.md: grão por item na trusted e categoria por dia na refined; chave item_id para deduplicação; "
        "partição por data do pedido com partition projection; Parquet Snappy; meta de custo cumprida em 6.764 B; "
        "e janela de 3 dias com backfill pontual. Obrigado.",
    )

    def estilo_dec(i, j, val):
        if i == 0:
            return 13.5, CINZA, True, PP_ALIGN.LEFT
        cor = LARANJA if (i == 5 and j == 2) else (TEXTO if j != 1 else SUBTEXTO)
        return 17, cor, j != 1, PP_ALIGN.LEFT

    tabela_editorial(s, 0.75, 1.88, 11.83, [2.15, 5.38, 4.3], [
        ("DECISÃO", "O QUE ESCOLHEMOS", "RESULTADO MEDIDO"),
        ("Grão", "Item na trusted e categoria por dia na refined", f"{br(tf_['linhas'])} itens → 300 linhas"),
        ("Chave", "item_id na deduplicação e pedido_id no ticket", f"{br(cd['duplicatas_removidas'])} duplicatas removidas"),
        ("Partição", "Data do pedido (dt) com partition projection", "30 de 60 partições lidas"),
        ("Formato", "Parquet Snappy com valores em decimal", f"{br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x menor que o CSV"),
        ("Custo", "Meta ≤ 128 KiB declarada no Terraform", f"{br(by['refined'])} B ({br(reducao, 1)}x menos)"),
        ("Atraso", "Janela de 3 dias com backfill pontual auditado", f"+{br(part['linhas_recuperadas_fora_da_janela'])} itens (59/59 intactas)"),
    ], 0.70, estilo_dec)
    return deck.prs


def main():
    dados = numeros()
    prs = construir(dados)
    prs.save(PPTX)
    print(f"gerado {PPTX.relative_to(RAIZ)} ({len(prs.slides)} slides)")
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("soffice não encontrado", file=sys.stderr)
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
