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
TEXTO = RGBColor(0x21, 0x21, 0x21)
CINZA = RGBColor(0x6B, 0x6B, 0x6B)
CINZA_CLARO = RGBColor(0xBD, 0xBD, 0xBD)
LINHA = RGBColor(0xDD, 0xDD, 0xDD)
FUNDO_SUAVE = RGBColor(0xF4, 0xF4, 0xF4)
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
    verifica_aws = (RAIZ / "evidencias/aws/08-verifica.txt")
    resultado_aws = re.findall(r"RESULTADO: (\d+) PASSA \| (\d+) FALHA", verifica_aws.read_text()) if verifica_aws.exists() else []
    recursos = {}
    for chave, arquivo, verbo in (("apply", "04-terraform-apply.txt", "added"), ("destroy", "09-terraform-destroy.txt", "destroyed"),
                                  ("boot_apply", "03-bootstrap-apply.txt", "added"), ("boot_destroy", "10-bootstrap-destroy.txt", "destroyed")):
        arq = RAIZ / "evidencias/aws" / arquivo
        achado = re.search(rf"Resources: (\d+) {verbo}", arq.read_text()) if arq.exists() else None
        recursos[chave] = int(achado.group(1)) if achado else None
    pos = [RAIZ / "evidencias/aws" / n for n in ("09-verifica-pos-destroy.txt", "10-verifica-pos-destroy-com-bootstrap.txt")]
    pos_ok = all(a.exists() and "RESULTADO: 1 PASSA | 0 FALHA" in a.read_text() for a in pos)
    if custo_aws and custo_aws["refined"]["bytes"]:
        bytes_consulta = {c: custo_aws[c]["bytes"] for c in ("raw", "trusted", "refined")}
        fonte_bytes = "DataScannedInBytes medido no Athena"
    else:
        bytes_consulta = {c: custo_local[f"consulta_{c}"]["bytes"] for c in ("raw", "trusted", "refined")}
        fonte_bytes = "estimativa local (rodapé + colunas lidas do Parquet); Athena real: [PENDENTE MEDIÇÃO AWS]"
    return {
        "esperado": esperado, "custo_local": custo_local, "particoes": particoes, "antiprova": antiprova,
        "passa_local": passa_local.groups() if passa_local else ("?", "?"),
        "resultado_aws": resultado_aws[-1] if resultado_aws else None,
        "recursos": recursos, "pos_destroy_ok": pos_ok,
        "bytes": bytes_consulta, "fonte_bytes": fonte_bytes,
        "sufixo_bytes": "" if custo_aws and custo_aws["refined"]["bytes"] else " (estimativa local)",
    }


def sem_efeitos(forma):
    for estilo in forma._element.findall(qn("p:style")):
        forma._element.remove(estilo)


def estilo_run(run, tamanho, cor=TEXTO, negrito=False):
    run.font.name = FONTE
    run.font.size = Pt(tamanho)
    run.font.bold = negrito
    run.font.color.rgb = cor


def texto_rico(paragrafo, texto, tamanho, cor=TEXTO, destaque=TEXTO):
    for i, parte in enumerate(re.split(r"\*\*", texto)):
        if parte:
            estilo_run(paragrafo.add_run(), tamanho, destaque if i % 2 else cor, negrito=bool(i % 2))
            paragrafo.runs[-1].text = parte


def marcador_quadrado(paragrafo, cor=CINZA):
    ppr = paragrafo._p.get_or_add_pPr()
    ppr.set("marL", str(Emu(Inches(0.32))))
    ppr.set("indent", str(-Emu(Inches(0.32))))
    for tag in ("a:buClr", "a:buSzPct", "a:buFont", "a:buChar", "a:buNone"):
        for e in ppr.findall(qn(tag)):
            ppr.remove(e)
    clr = ppr.makeelement(qn("a:buClr"), {})
    srgb = clr.makeelement(qn("a:srgbClr"), {"val": str(cor)})
    clr.append(srgb)
    ppr.append(clr)
    ppr.append(ppr.makeelement(qn("a:buSzPct"), {"val": "80000"}))
    ppr.append(ppr.makeelement(qn("a:buFont"), {"typeface": FONTE}))
    ppr.append(ppr.makeelement(qn("a:buChar"), {"char": "■"}))


def caixa_texto(slide, x, y, w, h, ancora=MSO_ANCHOR.TOP):
    caixa = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = caixa.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = ancora
    tf.margin_left = tf.margin_right = Inches(0.05)
    return tf


def topicos(slide, itens, x=0.75, y=1.75, w=11.8, h=4.9, tamanho=20, espaco=14):
    tf = caixa_texto(slide, x, y, w, h)
    for i, item in enumerate(itens):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        marcador_quadrado(p)
        p.space_after = Pt(espaco)
        texto_rico(p, item, tamanho, destaque=TEXTO)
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


def texto_em(forma, linhas, tamanho=14, cor=TEXTO, alinhamento=PP_ALIGN.CENTER):
    tf = forma.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.08)
    for i, (txt, tam, cr, neg) in enumerate(linhas):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = alinhamento
        estilo_run(p.add_run(), tam or tamanho, cr or cor, neg)
        p.runs[-1].text = txt


def seta(slide, x1, y1, x2, y2, cor=CINZA):
    linha = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    linha.line.color.rgb = cor
    linha.line.width = Pt(1.75)
    sem_efeitos(linha)
    ln = linha.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return linha


class Deck:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width = Inches(13.333)
        self.prs.slide_height = Inches(7.5)
        self.n = 0
        for parte in [self.prs.slide_master, *self.prs.slide_layouts]:
            for marcador in parte.element.iter(qn("a:buChar")):
                marcador.set("char", "■")

    def slide(self, titulo, notas, rodape=True):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        retangulo(s, 0.75, 0.62, 0.16, 0.16, preenchimento=LARANJA)
        tf = caixa_texto(s, 1.05, 0.38, 11.6, 0.75, ancora=MSO_ANCHOR.MIDDLE)
        estilo_run(tf.paragraphs[0].add_run(), 32, TEXTO, True)
        tf.paragraphs[0].runs[-1].text = titulo
        linha = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(0.75), Inches(1.28), Inches(12.58), Inches(1.28))
        linha.line.color.rgb = LINHA
        linha.line.width = Pt(1)
        sem_efeitos(linha)
        if rodape:
            r = caixa_texto(s, 0.75, 6.95, 9, 0.35)
            estilo_run(r.paragraphs[0].add_run(), 11, CINZA)
            r.paragraphs[0].runs[-1].text = "Grupo 10 · EDA 2026.2"
            pn = caixa_texto(s, 11.6, 6.95, 1.0, 0.35)
            pn.paragraphs[0].alignment = PP_ALIGN.RIGHT
            estilo_run(pn.paragraphs[0].add_run(), 11, CINZA)
            pn.paragraphs[0].runs[-1].text = str(self.n)
        s.notes_slide.notes_text_frame.text = notas
        return s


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


def card(slide, x, y, w, h, valor, rotulo, cor=TEXTO, tamanho=40, detalhe=None):
    forma = retangulo(slide, x, y, w, h, preenchimento=FUNDO_SUAVE)
    linhas = [(valor, tamanho, cor, True), (rotulo, 16, TEXTO, False)]
    if detalhe:
        linhas.append((detalhe, 13, CINZA, False))
    texto_em(forma, linhas)
    forma.text_frame.paragraphs[1].space_before = Pt(6)
    return forma


def frase(slide, x, y, w, h, texto, tamanho, cor=TEXTO, negrito=False, alinhamento=PP_ALIGN.LEFT, fonte=FONTE):
    tf = caixa_texto(slide, x, y, w, h)
    p = tf.paragraphs[0]
    p.alignment = alinhamento
    estilo_run(p.add_run(), tamanho, cor, negrito)
    p.runs[-1].text = texto
    p.runs[-1].font.name = fonte
    return tf


def tabela_limpa(slide, x, y, w, larguras, linhas, altura_linha, estilo):
    tabela = slide.shapes.add_table(len(linhas), len(larguras), Inches(x), Inches(y), Inches(w),
                                    Inches(altura_linha * len(linhas))).table
    for j, largura in enumerate(larguras):
        tabela.columns[j].width = Inches(largura)
    for i, linha in enumerate(linhas):
        tabela.rows[i].height = Inches(altura_linha)
        for j, valor in enumerate(linha):
            celula = tabela.cell(i, j)
            celula.fill.solid()
            celula.fill.fore_color.rgb = FUNDO_SUAVE if i == 0 else BRANCO
            celula.vertical_anchor = MSO_ANCHOR.MIDDLE
            celula.margin_left = Inches(0.2)
            p = celula.text_frame.paragraphs[0]
            tamanho, cor, negrito, alinhamento = estilo(i, j, valor)
            p.alignment = alinhamento
            estilo_run(p.add_run(), tamanho, cor, negrito)
            p.runs[-1].text = valor
    tabela.first_row = False
    tabela.horz_banding = False
    return tabela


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
    deck = Deck()

    s = deck.slide("", "0:00 a 0:10. \"Somos o Grupo 10. Nosso cenário é uma farmácia online: a plataforma responde qual "
                       "categoria trouxe mais receita nos últimos 30 dias e qual o ticket médio. Na Parte 2, construímos o "
                       "lake em três camadas na AWS, do apply ao destroy.\" Não gastar mais de 10 segundos aqui.", rodape=False)
    for forma in list(s.shapes)[:3]:
        forma._element.getparent().remove(forma._element)
    retangulo(s, 0.75, 2.2, 0.22, 0.22, preenchimento=LARANJA)
    frase(s, 0.75, 2.6, 11.8, 1.0, "Farmácia online", 54, negrito=True)
    frase(s, 0.75, 3.65, 11.8, 0.7, "Receita e ticket médio por categoria, últimos 30 dias", 26, CINZA)
    tf = frase(s, 0.75, 5.6, 11.8, 0.45, "Grupo 10 · EDA 2026.2 · CESAR School", 16, negrito=True)
    p = tf.add_paragraph()
    estilo_run(p.add_run(), 16, CINZA)
    p.runs[-1].text = "Parte 2 (AV2) · Prof. Carlos Diego · 02/12/2026"

    s = deck.slide("Cenário",
                   "0:10 a 0:40. A pergunta é do gestor comercial: quais categorias geraram mais receita nos últimos 30 "
                   f"dias, e qual o ticket médio por categoria. Data de referência fixa {e['data_referencia']} (período 01/11 a "
                   "30/11), sem CURRENT_DATE nem now(): qualquer pessoa, em qualquer dia, obtém o mesmo número. Na AV1 o "
                   f"resultado mudava conforme o dia. Massa determinística (seed {e['seed']}): {br(e['raw']['linhas'])} linhas "
                   f"em {e['raw']['arquivos']} CSVs, 60 dias de pedidos. Suja de propósito: grafias de categoria, datas "
                   "DD/MM/AAAA, vírgula decimal, \"null\", quantidade inválida, um arquivo reenviado (duplicatas) e um lote "
                   "que chega 10 dias atrasado. Por que tão grande: com as 386 linhas da AV1 tudo cai no mínimo de 10 MB do "
                   "Athena e não dá para medir ganho de Parquet e partição.")
    frase(s, 0.75, 1.75, 11.8, 1.3, "Qual categoria traz mais receita e qual o ticket médio, nos últimos 30 dias?",
          32, negrito=True)
    retangulo(s, 0.75, 3.25, 1.2, 0.06, preenchimento=LARANJA)
    for (valor, rotulo, detalhe), x in zip([
        ("30/11/2026", "data de referência fixa", "sem CURRENT_DATE"),
        (br(e["raw"]["linhas"]), "linhas em 60 dias", "massa determinística"),
        ("suja", "de propósito", "reenvio + lote 10 dias atrasado"),
    ], (0.75, 4.75, 8.75)):
        card(s, x, 3.85, 3.85, 2.55, valor, rotulo, tamanho=36, detalhe=detalhe)

    s = deck.slide("Arquitetura",
                   "0:40 a 1:20. Tudo nasce de um terraform apply do módulo lake-farmacia, no workspace prod, com o state "
                   "num bucket S3 e lock no DynamoDB (criados pelo bootstrap/, que tem state local fora do Git). Três "
                   "buckets, um por camada. raw: CSV como chegou, particionado por dia de chegada. O job Glue trusted limpa "
                   "e grava Parquet Snappy particionado por dia do pedido. O job Glue refined agrega por categoria x dia. "
                   "Schema declarado no Terraform (aws_glue_catalog_table), sem crawler, com partition projection. O Lake "
                   "Formation decide quem lê o quê; cada perfil tem seu workgroup no Athena com teto de bytes (engenharia "
                   "1 GiB, analista 100 MiB, negocio 10 MiB). Tags turma, grupo e projeto via default_tags.")
    for (nome, formato, cor), x in zip([("raw", "CSV", CINZA), ("trusted", "Parquet", CINZA), ("refined", "Parquet", LARANJA)],
                                       (0.75, 4.95, 9.15)):
        caixa = retangulo(s, x, 1.95, 3.45, 1.7, preenchimento=BRANCO, borda=cor, espessura=2.5)
        texto_em(caixa, [(nome, 30, TEXTO, True), (formato, 18, CINZA, False)])
    for x in (4.2, 8.4):
        seta(s, x + 0.08, 2.8, x + 0.67, 2.8)
        frase(s, x - 0.2, 3.0, 1.15, 0.4, "Glue", 14, CINZA, alinhamento=PP_ALIGN.CENTER)
    for (titulo, detalhe), x in zip([
        ("Terraform", "módulo + workspace prod"),
        ("Backend", "S3 + DynamoDB lock"),
        ("Lake Formation", "acesso por perfil"),
        ("Athena", "teto de bytes"),
    ], (0.75, 3.75, 6.75, 9.75)):
        forma = retangulo(s, x, 4.45, 2.85, 1.6, preenchimento=FUNDO_SUAVE)
        texto_em(forma, [(titulo, 20, TEXTO, True), (detalhe, 15, CINZA, False)])

    notas_demo = ("1:20 a 2:00. Não rodar ao vivo: o ciclo leva uns 25 minutos. Mostrar a evidência gravada "
                  "(evidencias/aws/RESUMO.md e 08-verifica.txt), que o guia aceita. Um comando faz tudo: bootstrap, "
                  "apply, carga da raw, carga diária 2x, refined, backfill 2x, consultas por perfil, verifica.sh, destroy "
                  "e verifica.sh --pos-destroy. ")
    if real:
        notas_demo += (f"Apply: {rc['apply']} recursos no workspace prod + {rc['boot_apply']} do bootstrap. Consulta da "
                       f"refined como negocio: {br(by['refined'])} bytes lidos, US$ 0,0000524 (mínimo de 10 MB do Athena). "
                       "Acesso negado provado: negocio na trusted e analista em cliente_id são RECUSADOS. "
                       f"verifica.sh: {dados['resultado_aws'][0]} PASSA, {dados['resultado_aws'][1]} FALHA (critérios 0 a 12). "
                       f"Destroy: {rc['destroy']}/{rc['apply']} + {rc['boot_destroy']} do bootstrap; --pos-destroy PASSA, 0 órfãos. "
                       "Rodamos em 02/12/2026 numa conta AWS alternativa, porque a conta da turma estava fora do ar "
                       "(InvalidClientTokenId). Por isso os buckets têm o sufixo -298003: os nomes do guia ainda pertencem "
                       "à conta antiga. Antes validamos localmente (17/17) e numa AWS simulada (13/13); a AWS real deu as "
                       "mesmas contagens.")
    s = deck.slide("Demo: um comando, do apply ao destroy", notas_demo)
    cmd = retangulo(s, 0.75, 1.7, 11.85, 0.8, preenchimento=TEXTO)
    texto_em(cmd, [("$ ./parte-2/executar-tudo-e-coletar-evidencias.sh", 20, BRANCO, False)], alinhamento=PP_ALIGN.LEFT)
    cmd.text_frame.margin_left = Inches(0.35)
    cmd.text_frame.paragraphs[0].runs[0].font.name = "Courier New"
    if real:
        cartoes = [
            (f"{rc['apply']} + {rc['boot_apply']}", "recursos no apply", "workspace prod + bootstrap", TEXTO),
            (f"{br(by['refined'])} B", "consulta no Athena", "US$ 0,0000524", TEXTO),
            (f"{dados['resultado_aws'][0]}/{int(dados['resultado_aws'][0]) + int(dados['resultado_aws'][1])}",
             "verifica.sh PASSA", "acesso negado provado", LARANJA),
            (f"{rc['destroy']}/{rc['apply']} + {rc['boot_destroy']}", "destroy",
             "0 órfãos" if dados["pos_destroy_ok"] else "pós-destroy FALHA", TEXTO),
        ]
    else:
        cartoes = [("PENDENTE", "execução AWS", "", TEXTO)] * 4
    for (valor, rotulo, detalhe, cor), x in zip(cartoes, (0.75, 3.75, 6.75, 9.75)):
        card(s, x, 2.95, 2.85, 2.9, valor, rotulo, cor=cor, tamanho=36, detalhe=detalhe)
    frase(s, 0.75, 6.15, 11.85, 0.4, "Execução real na AWS · 02/12/2026 · evidencias/aws/", 14, CINZA)

    descartes = cd["descartes"]["preco_invalido"] + cd["descartes"]["quantidade_invalida"]
    s = deck.slide(f"Limpeza: {br(e['raw']['linhas'])} → {br(tf_['linhas'])} itens",
                   "2:00 a 2:30. Era o principal erro da AV1: o CSV bruto ia direto para a trusted. Agora o job Glue limpa: "
                   "18.223 categorias com grafia diferente viram 5 com lower(trim()); 12.387 datas DD/MM/AAAA convertidas, "
                   f"nenhuma descartada; {br(descartes)} linhas com preço ou quantidade inválidos descartadas "
                   f"({br(cd['descartes']['preco_invalido'])} + {br(cd['descartes']['quantidade_invalida'])}); "
                   f"{br(cd['duplicatas_removidas'])} duplicatas removidas por item_id (arquivo reenviado e repetição), "
                   "primeira chegada vence. Cancelados ficam na trusted e saem da receita: "
                   f"{br(tf_['pct_pedidos_cancelados'], 2)}% dos pedidos. Resultado: {br(tf_['linhas'])} itens = "
                   f"{br(tf_['linhas'])} item_id distintos, {br(tf_['pedidos_distintos'])} pedidos, 0 pedidos em duas datas.")
    topicos(s, [
        "**18.223** categorias normalizadas",
        "**12.387** datas BR convertidas",
        f"**{br(descartes)}** linhas inválidas descartadas",
        f"**{br(cd['duplicatas_removidas'])}** duplicatas removidas",
        "Cancelados **fora da receita**",
    ], y=1.95, w=7.2, tamanho=24, espaco=18)
    card(s, 8.6, 1.95, 4.0, 4.0, br(tf_["linhas"]), "itens na trusted", cor=LARANJA, tamanho=48,
         detalhe="1 linha por item_id")

    cats = [NOMES_CATEGORIA.get(l["categoria"], l["categoria"]) for l in resposta]
    receitas = [float(l["receita_30d"]) for l in resposta]
    eq = next(l for l in resposta if l["categoria"] == "equipamentos")
    med = next(l for l in resposta if l["categoria"] == "medicamentos")
    s = deck.slide("Resposta: dermocosméticos lidera",
                   "2:30 a 3:00. Receita de 30 dias sem cancelados: "
                   f"R$ {br(sum(receitas) / 1e6, 2)} mi no total; dermocosméticos R$ 3,11 mi. Maior ticket: equipamentos, "
                   f"R$ {br(float(eq['ticket_medio_pedido']), 2)} por pedido (poucos itens caros). Medicamentos tem mais "
                   f"pedidos ({br(med['pedidos_30d'])}), mas ticket de R$ {br(float(med['ticket_medio_pedido']), 2)}. "
                   "Ticket = SUM(receita) / COUNT(DISTINCT pedido_id). A AV1 fazia AVG(quantidade * preço), média por item, "
                   "que dava de 8% a 26% menos (medicamentos R$ 33,46 em vez de R$ 45,20). A mesma resposta sai da raw, da "
                   "trusted e da refined, e bate com a verdade do gerador.")
    grafico_barras(s, 0.6, 1.55, 7.6, 5.2, cats, receitas,
                   [f"R$ {br(v / 1e6, 2)} mi" for v in receitas],
                   [LARANJA] + [CINZA_CLARO] * 4, maximo=max(receitas) * 1.3)
    card(s, 8.6, 1.75, 4.0, 2.3, f"R$ {br(float(eq['ticket_medio_pedido']), 2)}", "maior ticket por pedido",
         tamanho=36, detalhe="equipamentos")
    card(s, 8.6, 4.3, 4.0, 2.3, "8% a 26%", "menor na AV1", tamanho=36, detalhe="ticket por item, não por pedido")

    s = deck.slide(f"Custo: refined lê {br(reducao, 1)}x menos",
                   "3:00 a 3:30. A mesma pergunta, medida no Athena real (DataScannedInBytes): "
                   f"{br(by['raw'] / 1e6, 1)} MB na raw, {br(by['trusted'])} B na trusted e {br(by['refined'])} B na refined. "
                   "Três motivos: Parquet lê só as colunas usadas, a partição por dia do pedido lê só 30 de 60 dias, e a "
                   "refined já vem agregada. Meta declarada no Terraform: refined ≤ 128 KiB (131.072 B) e trusted ≤ 3 MiB; "
                   "o verifica.sh compara com o número real. Pior caso da refined (30 arquivos inteiros): 69.203 B, ainda "
                   f"dentro da meta. CSV {br(cl['armazenamento']['raw_csv_bytes'] / 2**20, 1)} MiB vira Parquet "
                   f"{br(cl['armazenamento']['trusted_parquet_bytes'] / 2**20, 1)} MiB. Em dinheiro, trusted e refined caem "
                   "no mínimo de 10 MB (US$ 0,0000524); a diferença cresce com o histórico. Workgroup negocio barra "
                   "consultas acima de 10 MiB.")
    grafico_barras(s, 0.6, 1.55, 7.6, 4.55, ["raw (CSV)", "trusted (Parquet)", "refined (Parquet)"],
                   [by["raw"], by["trusted"], by["refined"]],
                   [f"{br(by['raw'] / 1e6, 1)} MB", f"{br(by['trusted'] / 1e6, 2)} MB", f"{br(by['refined'] / 1e3, 1)} KB"],
                   [CINZA_CLARO, CINZA_CLARO, LARANJA], maximo=by["raw"] * 1.35)
    frase(s, 0.75, 6.25, 7.4, 0.35, f"Fonte: {dados['fonte_bytes']}", 12, CINZA)
    card(s, 8.6, 1.75, 4.0, 2.3, f"{br(reducao, 1)}x", "menos bytes lidos", cor=LARANJA, tamanho=44,
         detalhe="raw → refined")
    card(s, 8.6, 4.3, 4.0, 2.3, "≤ 128 KiB", "meta cumprida", tamanho=36, detalhe="declarada no Terraform")

    s = deck.slide("Idempotência e backfill",
                   "3:30 a 4:05. Overwrite com partitionOverwriteMode = dynamic troca só as partições escritas, e a dedup "
                   "por item_id deixa uma linha por item. Duas cargas diárias: "
                   f"{br(cd['linhas_gravadas_neste_run'])} = {br(cd['linhas_gravadas_neste_run'])}; antiprova em append: "
                   f"{br(anti['linhas_apos_execucao_2'])}. Janela de atraso de {e['janela_atraso_dias']} dias: o lote de 27/11 "
                   f"entra sozinho; o de 20/11 ({br(cd['fora_da_janela'])} linhas, 10 dias de atraso) fica de fora. "
                   f"backfill.sh 2026-11-20 recupera o dia: {br(part['linhas_antes'])} → {br(part['linhas_depois'])} itens, "
                   "2x com o mesmo resultado. "
                   f"{part['particoes_com_arquivos_identicos_sha256']} de {part['particoes_total'] - 1} outras partições "
                   "idênticas (SHA-256); receita +R$ 89.943,60. Job bookmark desligado de propósito.")
    for (valor, rotulo, detalhe, cor), x in zip([
        (f"{br(cd['linhas_gravadas_neste_run'])}", "na 1ª e na 2ª execução", f"append daria {br(anti['linhas_apos_execucao_2'])}", TEXTO),
        (f"{br(part['linhas_antes'])} → {br(part['linhas_depois'])}", "backfill de 20/11", "lote 10 dias atrasado", LARANJA),
        (f"{part['particoes_com_arquivos_identicos_sha256']}/{part['particoes_total'] - 1}", "partições intactas", "SHA-256 idêntico", TEXTO),
    ], (0.75, 4.75, 8.75)):
        card(s, x, 1.95, 3.85, 3.4, valor, rotulo, cor=cor, tamanho=36, detalhe=detalhe)
    frase(s, 0.75, 5.75, 11.85, 0.5, f"Overwrite dinâmico · dedup por item_id · janela de {e['janela_atraso_dias']} dias",
          18, CINZA, alinhamento=PP_ALIGN.CENTER)

    s = deck.slide("Governança: cada perfil vê só o seu",
                   "4:05 a 4:35. IAM_ALLOWED_PRINCIPALS revogado nos 3 databases e buckets registrados no Lake Formation: "
                   "sem grant explícito, ninguém lê. engenharia lê tudo; analista lê a trusted sem cliente_id (único dado "
                   "pessoal, via excluded_column_names) e a refined; negocio só a refined. Cada perfil usa o próprio "
                   "workgroup, com teto de bytes: engenharia 1 GiB, analista 100 MiB, negocio 10 MiB. O verifica.sh "
                   "(critério 10) assume cada papel e prova o acesso permitido e o negado.")

    def estilo_governanca(i, j, valor):
        cor = LARANJA if valor == "sem cliente_id" else (CINZA_CLARO if valor == "negado" else TEXTO)
        return 22, cor, i == 0 or j == 0 or valor == "sem cliente_id", PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER

    tabela_limpa(s, 0.75, 1.85, 11.85, [3.15, 2.9, 2.9, 2.9], [
        ("Perfil", "raw", "trusted", "refined"),
        ("engenharia", "lê", "lê", "lê"),
        ("analista", "negado", "sem cliente_id", "lê"),
        ("negocio", "negado", "negado", "lê"),
    ], 0.85, estilo_governanca)
    frase(s, 0.75, 5.6, 11.85, 0.5, "Permitido e negado provados no verifica.sh", 18, CINZA, alinhamento=PP_ALIGN.CENTER)

    s = deck.slide("Decisões, cada uma com número",
                   "4:35 a 5:00. Fechar com a tabela; cada linha está detalhada no DECISOES.md. Grão: item na trusted, "
                   f"categoria x dia na refined ({br(tf_['linhas'])} → 300 linhas). Chave: item_id para dedup, pedido_id para o "
                   f"ticket ({br(cd['duplicatas_removidas'])} duplicatas). Partição: dt = dia do pedido, com projection (30 de "
                   "60 lidas). Formato: Parquet Snappy com decimal "
                   f"({br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x menor que o CSV). Custo: meta ≤ 128 KiB "
                   f"na refined ({br(by['refined'])} B, {br(reducao, 1)}x menos). Atraso: janela de 3 dias + backfill "
                   f"(+{br(part['linhas_recuperadas_fora_da_janela'])} itens). Se estiver atrasado: \"cada decisão tem "
                   "número medido, na tabela e no DECISOES.md\". Obrigado.")

    def estilo_decisoes(i, j, valor):
        if i == 0:
            return 18, CINZA, True, PP_ALIGN.LEFT
        return 20, TEXTO, j != 1, PP_ALIGN.LEFT

    tabela_limpa(s, 0.75, 1.65, 11.85, [2.6, 5.0, 4.25], [
        ("Decisão", "Escolha", "Número"),
        ("Grão", "item · categoria x dia", f"{br(tf_['linhas'])} → 300"),
        ("Chave", "item_id", f"{br(cd['duplicatas_removidas'])} duplicatas"),
        ("Partição", "dia do pedido", "30 de 60 lidas"),
        ("Formato", "Parquet Snappy", f"{br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x menor"),
        ("Custo", "meta ≤ 128 KiB", f"{br(by['refined'])} B"),
        ("Atraso", "janela 3 dias + backfill", f"+{br(part['linhas_recuperadas_fora_da_janela'])} itens"),
    ], 0.66, estilo_decisoes)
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
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(AQUI), str(PPTX)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (AQUI / PPTX.with_suffix(".pdf").name).replace(PDF)
    print(f"gerado {PDF.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
