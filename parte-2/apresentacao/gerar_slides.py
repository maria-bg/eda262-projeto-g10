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
        estilo_run(tf.paragraphs[0].add_run(), 30, TEXTO, True)
        tf.paragraphs[0].runs[-1].text = titulo
        linha = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(0.75), Inches(1.28), Inches(12.58), Inches(1.28))
        linha.line.color.rgb = LINHA
        linha.line.width = Pt(1)
        sem_efeitos(linha)
        if rodape:
            r = caixa_texto(s, 0.75, 6.95, 9, 0.35)
            estilo_run(r.paragraphs[0].add_run(), 11, CINZA)
            r.paragraphs[0].runs[-1].text = "EDA 2026.2 · Grupo 10 · Farmácia online · Parte 2"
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


def construir(dados):
    e = dados["esperado"]
    cl = dados["custo_local"]
    tf_ = e["trusted_final"]
    cd = e["carga_diaria"]
    resposta = e["resposta_final"]["linhas"]
    by = dados["bytes"]
    reducao = by["raw"] / by["refined"]
    deck = Deck()

    s = deck.slide("", "0:00 a 0:10. Apresentar o grupo e a pergunta em uma frase.", rodape=False)
    for forma in list(s.shapes)[:3]:
        forma._element.getparent().remove(forma._element)
    retangulo(s, 0.75, 2.05, 0.22, 0.22, preenchimento=LARANJA)
    tf = caixa_texto(s, 0.75, 2.45, 11.8, 1.9)
    estilo_run(tf.paragraphs[0].add_run(), 40, TEXTO, True)
    tf.paragraphs[0].runs[-1].text = "Farmácia online: receita e ticket médio por categoria nos últimos 30 dias"
    tf = caixa_texto(s, 0.75, 4.45, 11.8, 0.6)
    estilo_run(tf.paragraphs[0].add_run(), 22, CINZA)
    tf.paragraphs[0].runs[-1].text = "Parte 2 (AV2): data lake raw → trusted → refined na AWS, do apply ao destroy"
    tf = caixa_texto(s, 0.75, 5.7, 11.8, 0.9)
    estilo_run(tf.paragraphs[0].add_run(), 16, TEXTO, True)
    tf.paragraphs[0].runs[-1].text = "Grupo 10 · EDA 2026.2 · CESAR School"
    p = tf.add_paragraph()
    estilo_run(p.add_run(), 16, CINZA)
    p.runs[-1].text = "Prof. Carlos Diego · 02/12/2026"

    s = deck.slide("Cenário: qual categoria traz mais receita?",
                   "0:10 a 0:40. A pergunta é do gestor comercial. Data fixa: qualquer pessoa, em qualquer dia, obtém o mesmo número. "
                   "A massa é sintética, mas suja de propósito, com os problemas que a AV1 não tratava.")
    topicos(s, [
        "Pergunta: quais categorias geraram mais receita nos últimos 30 dias, e qual o **ticket médio** por categoria?",
        f"Data de referência **fixa {e['data_referencia']}**: período 01/11 a 30/11, sem CURRENT_DATE nem now()",
        f"Massa determinística (seed {e['seed']}): **{br(e['raw']['linhas'])} linhas** em {e['raw']['arquivos']} CSVs, 60 dias de pedidos",
        "Sujeira plantada: grafias de categoria, datas DD/MM/AAAA, vírgula decimal, \"null\", quantidade inválida",
        "Um arquivo **reenviado** (duplicatas) e um lote que chega **10 dias atrasado**",
    ])

    s = deck.slide("Arquitetura: um módulo Terraform, três camadas",
                   "0:40 a 1:20. Tudo nasce do terraform apply no workspace prod, com state no S3 e lock no DynamoDB. "
                   "Schema declarado no IaC, nenhum crawler. Cada camada tem um bucket e um database; o Lake Formation decide quem lê o quê.")
    camadas = [
        ("raw", "CSV como chegou", "dt = dia de chegada", CINZA),
        ("trusted", "Parquet Snappy, limpo", "dt = dia do pedido", CINZA),
        ("refined", "Parquet, categoria x dia", "dt = dia do pedido", LARANJA),
    ]
    xs = [0.75, 4.95, 9.15]
    for (nome, formato, part, cor), x in zip(camadas, xs):
        caixa = retangulo(s, x, 1.75, 3.45, 1.55, preenchimento=BRANCO, borda=cor, espessura=2)
        texto_em(caixa, [(f"eda262-g10-lake-{nome}", 17, TEXTO, True), (formato, 14, CINZA, False), (part, 14, CINZA, False)])
    for x, rotulo in ((4.2, "Glue job trusted"), (8.4, "Glue job refined")):
        seta(s, x + 0.02, 2.52, x + 0.73, 2.52)
        tf = caixa_texto(s, x - 0.35, 3.33, 1.45, 0.6)
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        estilo_run(tf.paragraphs[0].add_run(), 12, CINZA)
        tf.paragraphs[0].runs[-1].text = rotulo
    faixas = [
        ("Glue Data Catalog", "3 databases, schema no Terraform, partition projection, sem crawler"),
        ("Lake Formation", "engenharia lê tudo · analista: trusted sem cliente_id + refined · negocio: só refined"),
        ("Athena", "um workgroup por perfil, com teto de bytes por consulta (1 GiB, 100 MiB, 10 MiB)"),
        ("Terraform", "módulo lake-farmacia · backend S3 + DynamoDB · workspace prod · tags turma, grupo, projeto"),
    ]
    for i, (nome, desc) in enumerate(faixas):
        y = 4.0 + i * 0.68
        faixa = retangulo(s, 0.75, y, 11.85, 0.56, preenchimento=FUNDO_SUAVE)
        tf = faixa.text_frame
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = Inches(0.2)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        estilo_run(p.add_run(), 15, TEXTO, True)
        p.runs[-1].text = f"{nome}   "
        estilo_run(p.add_run(), 15, CINZA)
        p.runs[-1].text = desc

    if dados["resultado_aws"]:
        status = f"verifica.sh na AWS: **{dados['resultado_aws'][0]} PASSA, {dados['resultado_aws'][1]} FALHA** (critérios 0 a 12)"
    else:
        status = ("verifica.sh na AWS: [PENDENTE MEDIÇÃO AWS] (conta da turma fora do ar); "
                  f"validação local **{dados['passa_local'][0]}/{int(dados['passa_local'][0]) + int(dados['passa_local'][1])} PASSA** e simulação **13/13**")
    rc = dados["recursos"]
    real = bool(dados["resultado_aws"] and rc["apply"] and rc["destroy"])
    notas_demo = ("1:20 a 2:00. Mostrar a evidência gravada (evidencias/aws/08-verifica.txt e RESUMO.md): apply, a consulta da refined "
                  "com bytes e custo, o verifica.sh e o destroy. ")
    if real:
        notas_demo += ("Rodamos em 02/12/2026 numa conta AWS alternativa, porque a conta da turma estava fora do ar "
                       "(InvalidClientTokenId). Por isso os buckets têm o sufixo -298003: os nomes do guia ainda pertencem à conta antiga. "
                       "Todo o resto está entregue e gravado em evidencias/aws/.")
    s = deck.slide("Demo: do zero ao destroy com um comando", notas_demo)
    cmd = retangulo(s, 0.75, 1.7, 11.85, 0.75, preenchimento=FUNDO_SUAVE)
    texto_em(cmd, [("./parte-2/executar-tudo-e-coletar-evidencias.sh", 20, TEXTO, True)], alinhamento=PP_ALIGN.LEFT)
    cmd.text_frame.margin_left = Inches(0.3)
    for run in cmd.text_frame.paragraphs[0].runs:
        run.font.name = "Courier New"
    if real:
        etapas = f"Apply: **{rc['apply']} recursos** (workspace prod) + {rc['boot_apply']} do bootstrap → carga → jobs 2x → backfill 2x → consultas"
        final = (f"Destroy: **{rc['destroy']}/{rc['apply']} + {rc['boot_destroy']}** do bootstrap; --pos-destroy "
                 f"{'**PASSA**, **0 órfãos**' if dados['pos_destroy_ok'] else 'FALHA'}")
    else:
        etapas = "Bootstrap → apply (workspace prod) → carga da raw → jobs 2x → backfill 2x → consultas → destroy"
        final = "Tudo gravado em evidencias/aws/ e os números AWS entram sozinhos no DECISOES.md"
    topicos(s, [
        etapas,
        f"Consulta da refined como **negocio**: {br(by['refined'])} bytes lidos{dados['sufixo_bytes']}, US$ 0,0000524 (mínimo de 10 MB)",
        "Acesso negado provado: negocio na trusted e analista em cliente_id são **RECUSADOS**",
        status,
        final,
    ], y=2.75, h=4.0, tamanho=18, espaco=12)

    s = deck.slide(f"Limpeza: {br(e['raw']['linhas'])} linhas viram {br(tf_['linhas'])} itens",
                   "2:00 a 2:30. Era o principal erro da AV1: o CSV ia direto para a trusted. Agora o job Glue limpa, e a conta fecha. "
                   "Datas em formato brasileiro são convertidas, não descartadas.")
    topicos(s, [
        "**18.223** categorias com grafia diferente → lower(trim()): **5** categorias",
        "**12.387** datas DD/MM/AAAA convertidas, **0** descartadas",
        f"**{br(cd['descartes']['preco_invalido'] + cd['descartes']['quantidade_invalida'])}** linhas com preço ou quantidade inválidos descartadas",
        f"**{br(cd['duplicatas_removidas'])}** duplicatas removidas por item_id (arquivo reenviado e repetição)",
        f"Cancelados ficam na trusted e **saem da receita**: {br(tf_['pct_pedidos_cancelados'], 2)}% dos pedidos",
    ], w=7.6)
    caixa = retangulo(s, 8.85, 1.85, 3.75, 3.6, preenchimento=FUNDO_SUAVE)
    texto_em(caixa, [(br(tf_["linhas"]), 40, LARANJA, True), ("itens na trusted", 16, TEXTO, False),
                     (f"= {br(tf_['linhas'])} item_id distintos", 14, CINZA, False),
                     (f"{br(tf_['pedidos_distintos'])} pedidos, 0 em duas datas", 14, CINZA, False)])

    s = deck.slide("Resposta: dermocosméticos lidera a receita",
                   "2:30 a 3:00. Receita sem cancelados. Ticket = receita dividida por pedidos distintos. "
                   "A mesma resposta sai da raw, da trusted e da refined, e bate com a verdade do gerador.")
    cats = [NOMES_CATEGORIA.get(l["categoria"], l["categoria"]) for l in resposta]
    receitas = [float(l["receita_30d"]) for l in resposta]
    grafico_barras(s, 0.6, 1.55, 7.2, 5.2, cats, receitas,
                   [f"R$ {br(v / 1e6, 2)} mi" for v in receitas],
                   [LARANJA] + [CINZA_CLARO] * 4, maximo=max(receitas) * 1.3)
    eq = next(l for l in resposta if l["categoria"] == "equipamentos")
    med = next(l for l in resposta if l["categoria"] == "medicamentos")
    topicos(s, [
        f"Receita de 30 dias: **R$ {br(sum(receitas) / 1e6, 2)} mi**, sem cancelados",
        f"Maior ticket: equipamentos, **R$ {br(float(eq['ticket_medio_pedido']), 2)}** por pedido",
        f"Medicamentos: mais pedidos ({br(med['pedidos_30d'])}), ticket de R$ {br(float(med['ticket_medio_pedido']), 2)}",
        "Ticket **por pedido**; a AV1 calculava por item (8% a 26% menor)",
        "Mesma resposta nas 3 camadas",
    ], x=8.0, y=1.9, w=4.7, tamanho=16, espaco=12)

    s = deck.slide(f"Custo: a mesma pergunta lê {br(reducao, 1)}x menos na refined",
                   "3:00 a 3:30. A meta de bytes está declarada no Terraform e o verifica.sh compara com o DataScannedInBytes. "
                   "Parquet lê só as colunas usadas; a partição por dia do pedido lê só 30 de 60 dias; a refined já vem agregada.")
    grafico_barras(s, 0.6, 1.55, 7.0, 4.6, ["raw (CSV)", "trusted (Parquet)", "refined (Parquet)"],
                   [by["raw"], by["trusted"], by["refined"]],
                   [f"{br(by['raw'] / 1e6, 1)} MB", f"{br(by['trusted'] / 1e6, 2)} MB", f"{br(by['refined'] / 1e3, 1)} KB"],
                   [CINZA_CLARO, CINZA_CLARO, LARANJA], maximo=by["raw"] * 1.35)
    tf = caixa_texto(s, 0.75, 6.25, 7.0, 0.5)
    estilo_run(tf.paragraphs[0].add_run(), 11, CINZA)
    tf.paragraphs[0].runs[-1].text = f"Fonte: {dados['fonte_bytes']}."
    topicos(s, [
        "Meta da refined: **≤ 128 KiB** por consulta",
        "Meta da trusted: **≤ 3 MiB**",
        f"CSV {br(cl['armazenamento']['raw_csv_bytes'] / 2**20, 1)} MiB → Parquet {br(cl['armazenamento']['trusted_parquet_bytes'] / 2**20, 1)} MiB (**{br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x**)",
        "Partição por dia do pedido: lê **30 de 60** dias",
        "Workgroup negocio barra consultas acima de **10 MiB**",
    ], x=7.9, y=1.9, w=4.8, tamanho=16, espaco=12)

    part = dados["particoes"]
    anti = dados["antiprova"]
    s = deck.slide("Idempotência e backfill: rodar de novo não muda nada",
                   "3:30 a 4:05. Overwrite dinâmico troca só as partições escritas e a dedup por item_id garante uma linha por item. "
                   "A antiprova com append mostra o que aconteceria sem isso. O backfill recupera o lote atrasado sem tocar nas outras partições.")
    topicos(s, [
        "Overwrite dinâmico por partição dt + dedup por item_id (primeira chegada vence)",
        f"Carga diária 2x: **{br(cd['linhas_gravadas_neste_run'])} = {br(cd['linhas_gravadas_neste_run'])}**; com append: {br(anti['linhas_apos_execucao_2'])} (antiprova)",
        f"Janela de atraso de **{e['janela_atraso_dias']} dias**: lote de 27/11 entra; lote de 20/11 ({br(cd['fora_da_janela'])} linhas) espera o backfill",
        f"backfill.sh 2026-11-20: **{br(part['linhas_antes'])} → {br(part['linhas_depois'])}** itens, 2x com o mesmo resultado",
        f"**{part['particoes_com_arquivos_identicos_sha256']} de {part['particoes_total'] - 1}** outras partições idênticas (SHA-256); receita +R$ 89.943,60",
    ])

    s = deck.slide("Governança: cada perfil vê só a sua camada",
                   "4:05 a 4:35. IAM_ALLOWED_PRINCIPALS revogado: sem grant do Lake Formation, ninguém lê. "
                   "O verifica.sh assume cada papel e prova o acesso permitido e o negado.")
    linhas_tabela = [
        ("Perfil", "raw", "trusted", "refined", "teto"),
        ("engenharia", "lê", "lê", "lê", "1 GiB"),
        ("analista", "negado", "sem cliente_id", "lê", "100 MiB"),
        ("negocio", "negado", "negado", "lê", "10 MiB"),
    ]
    tabela = s.shapes.add_table(4, 5, Inches(0.75), Inches(1.75), Inches(11.85), Inches(2.6)).table
    larguras = [2.6, 2.2, 2.85, 2.2, 2.0]
    for j, w in enumerate(larguras):
        tabela.columns[j].width = Inches(w)
    for i, linha in enumerate(linhas_tabela):
        for j, valor in enumerate(linha):
            celula = tabela.cell(i, j)
            celula.fill.solid()
            celula.fill.fore_color.rgb = FUNDO_SUAVE if i == 0 else BRANCO
            celula.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = celula.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER
            cor = LARANJA if valor == "sem cliente_id" else (CINZA if valor == "negado" else TEXTO)
            estilo_run(p.add_run(), 17, cor, i == 0 or j == 0 or valor == "sem cliente_id")
            p.runs[-1].text = valor
    tabela.first_row = False
    tabela.horz_banding = False
    topicos(s, [
        "IAM_ALLOWED_PRINCIPALS **revogado** nos 3 databases; buckets registrados no Lake Formation",
        "cliente_id é o único dado pessoal: o analista rastreia pedido e item, mas não o cliente",
        "Prova no verifica.sh: acesso **permitido e negado** para cada perfil",
    ], y=4.65, h=2.2, tamanho=17, espaco=10)

    s = deck.slide("Decisões de engenharia, cada uma com número",
                   "4:35 a 5:00. Fechar com a tabela. Cada linha está detalhada no DECISOES.md com a medição.")
    decisoes = [
        ("Decisão", "Escolha", "Número medido"),
        ("Grão", "item (trusted); categoria x dia (refined)", f"{br(tf_['linhas'])} → 300 linhas"),
        ("Chave", "item_id (dedup); pedido_id (ticket)", f"{br(cd['duplicatas_removidas'])} duplicatas removidas"),
        ("Partição", "dt = dia do pedido, projection", "30 de 60 partições lidas"),
        ("Formato", "Parquet Snappy, decimal", f"{br(cl['armazenamento']['compressao_trusted_vs_raw'], 1)}x menor que o CSV"),
        ("Custo", "meta ≤ 128 KiB na refined", f"{br(by['refined'])} B ({br(reducao, 1)}x menos)"),
        ("Atraso", "janela de 3 dias + backfill", f"+{br(part['linhas_recuperadas_fora_da_janela'])} itens recuperados"),
    ]
    tabela = s.shapes.add_table(len(decisoes), 3, Inches(0.75), Inches(1.7), Inches(11.85), Inches(4.9)).table
    for j, w in enumerate([2.2, 5.45, 4.2]):
        tabela.columns[j].width = Inches(w)
    for i, linha in enumerate(decisoes):
        for j, valor in enumerate(linha):
            celula = tabela.cell(i, j)
            celula.fill.solid()
            celula.fill.fore_color.rgb = FUNDO_SUAVE if i == 0 else BRANCO
            celula.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = celula.text_frame.paragraphs[0]
            cor = TEXTO
            estilo_run(p.add_run(), 17, cor, i == 0 or j != 1)
            p.runs[-1].text = valor
    tabela.first_row = False
    tabela.horz_banding = False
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
