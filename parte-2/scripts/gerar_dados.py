#!/usr/bin/env python3
import argparse
import csv
import datetime as dt
import json
import random
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

DATA_REFERENCIA_PADRAO = "2026-11-30"
JANELA_ATRASO_DIAS = 3
JANELA_PERGUNTA_DIAS = 30

COLUNAS = [
    "pedido_id", "item_id", "produto_nome", "categoria", "quantidade",
    "preco_unitario", "data_pedido", "status_pagamento", "cliente_id",
]

CATALOGO = {
    "medicamentos": [
        ("Dipirona 500mg 10cp", "8.90"), ("Paracetamol 750mg 20cp", "12.50"),
        ("Ibuprofeno 600mg 20cp", "18.30"), ("Amoxicilina 500mg 21cp", "32.90"),
        ("Omeprazol 20mg 28cp", "24.40"), ("Losartana 50mg 30cp", "15.90"),
        ("Loratadina 10mg 12cp", "14.70"), ("Soro Fisiológico 500ml", "7.20"),
    ],
    "higiene": [
        ("Sabonete Líquido 250ml", "11.90"), ("Shampoo Anticaspa 300ml", "29.50"),
        ("Fio Dental 50m", "8.80"), ("Escova de Dente Macia", "12.20"),
        ("Creme Dental 90g", "6.90"), ("Desodorante Roll-on 50ml", "16.40"),
        ("Absorvente Noturno 8un", "13.30"), ("Lenço Umedecido 50un", "10.90"),
    ],
    "dermocosmeticos": [
        ("Protetor Solar FPS 50 200ml", "79.90"), ("Hidratante Facial 60g", "64.00"),
        ("Creme para Mãos 100g", "28.50"), ("Sérum Vitamina C 30ml", "129.90"),
        ("Água Micelar 200ml", "49.90"), ("Gel de Limpeza Facial 150g", "58.90"),
    ],
    "vitaminas": [
        ("Vitamina C 1g Efervescente", "24.90"), ("Ômega 3 1000mg 60cp", "58.90"),
        ("Vitamina D3 2000UI 60cp", "39.90"), ("Complexo B 60cp", "21.90"),
        ("Magnésio Dimalato 60cp", "47.50"), ("Polivitamínico A-Z 60cp", "44.90"),
    ],
    "equipamentos": [
        ("Termômetro Digital", "39.90"), ("Medidor de Pressão Automático", "219.90"),
        ("Inalador Nebulizador", "189.90"), ("Glicosímetro", "99.90"),
        ("Oxímetro de Dedo", "119.90"),
    ],
}
PESO_CATEGORIA = {
    "medicamentos": 34, "higiene": 24, "dermocosmeticos": 16,
    "vitaminas": 16, "equipamentos": 10,
}
PESO_ITENS_POR_PEDIDO = {1: 30, 2: 28, 3: 20, 4: 12, 5: 6, 6: 4}
PESO_STATUS = {"pago": 80, "pendente": 12, "cancelado": 8}
FATOR_DIA_SEMANA = [1.05, 1.00, 0.98, 1.00, 1.08, 0.92, 0.82]
PEDIDOS_DIA_BASE = 1900
CLIENTES = 60000

TAXA_CATEGORIA_VARIANTE = 0.06
TAXA_STATUS_VARIANTE = 0.01
TAXA_PRODUTO_NULL = 0.015
TAXA_DATA_BR = 0.04
TAXA_PRECO_VIRGULA = 0.05
TAXA_PRECO_INVALIDO = 0.01
TAXA_QUANTIDADE_INVALIDA = 0.012
TAXA_DUPLICATA_NO_ARQUIVO = 0.005
FRACAO_LOTE_ATRASADO = 0.30
FRACAO_LOTE_FORA_JANELA = 0.25

CENTAVO = Decimal("0.01")


def escolher(rng, pesos):
    chaves = list(pesos)
    return rng.choices(chaves, weights=[pesos[k] for k in chaves], k=1)[0]


def gerar_pedidos(rng, referencia, dias):
    inicio = referencia - dt.timedelta(days=dias - 1)
    pedidos = []
    seq_pedido = 0
    seq_item = 0
    for i in range(dias):
        dia = inicio + dt.timedelta(days=i)
        tendencia = 1 + 0.004 * i
        ruido = rng.uniform(0.93, 1.07)
        n = int(PEDIDOS_DIA_BASE * FATOR_DIA_SEMANA[dia.weekday()] * tendencia * ruido)
        for _ in range(n):
            seq_pedido += 1
            pedido = {
                "pedido_id": f"PED-{seq_pedido:07d}",
                "data": dia,
                "status": escolher(rng, PESO_STATUS),
                "cliente_id": f"CLI-{rng.randint(1, CLIENTES):06d}",
                "itens": [],
            }
            usados = set()
            for _ in range(escolher(rng, PESO_ITENS_POR_PEDIDO)):
                categoria = escolher(rng, PESO_CATEGORIA)
                produto, preco = rng.choice(CATALOGO[categoria])
                if produto in usados:
                    continue
                usados.add(produto)
                seq_item += 1
                quantidade = 1 if categoria == "equipamentos" and rng.random() < 0.85 else rng.choice([1, 1, 1, 2, 2, 3, 4])
                pedido["itens"].append({
                    "item_id": f"ITM-{seq_item:08d}",
                    "produto_nome": produto,
                    "categoria": categoria,
                    "quantidade": quantidade,
                    "preco_unitario": Decimal(preco),
                })
            pedidos.append(pedido)
    return pedidos


def variante_categoria(rng, categoria):
    return rng.choice([
        categoria.upper(), categoria.capitalize(), f" {categoria}", f"{categoria} ",
        f"  {categoria.capitalize()} ",
    ])


def sujar_item(rng, pedido, item):
    linha = {
        "pedido_id": pedido["pedido_id"],
        "item_id": item["item_id"],
        "produto_nome": item["produto_nome"],
        "categoria": item["categoria"],
        "quantidade": str(item["quantidade"]),
        "preco_unitario": f"{item['preco_unitario']:.2f}",
        "data_pedido": pedido["data"].isoformat(),
        "status_pagamento": pedido["status"],
        "cliente_id": pedido["cliente_id"],
    }
    sujeiras = set()
    if rng.random() < TAXA_CATEGORIA_VARIANTE:
        linha["categoria"] = variante_categoria(rng, item["categoria"])
        sujeiras.add("categoria_variante")
    if rng.random() < TAXA_STATUS_VARIANTE:
        linha["status_pagamento"] = rng.choice([pedido["status"].upper(), f" {pedido['status']}"])
        sujeiras.add("status_variante")
    if rng.random() < TAXA_PRODUTO_NULL:
        linha["produto_nome"] = "null"
        sujeiras.add("produto_null")
    if rng.random() < TAXA_DATA_BR:
        linha["data_pedido"] = pedido["data"].strftime("%d/%m/%Y")
        sujeiras.add("data_br")
    sorteio = rng.random()
    if sorteio < TAXA_QUANTIDADE_INVALIDA:
        linha["quantidade"] = rng.choice(["0", "-1", "dois", ""])
        sujeiras.add("quantidade_invalida")
    elif sorteio < TAXA_QUANTIDADE_INVALIDA + TAXA_PRECO_INVALIDO:
        linha["preco_unitario"] = rng.choice(["", "0", "0,00", f"-{item['preco_unitario']:.2f}"])
        sujeiras.add("preco_invalido")
    elif rng.random() < TAXA_PRECO_VIRGULA:
        linha["preco_unitario"] = f"{item['preco_unitario']:.2f}".replace(".", ",")
        sujeiras.add("preco_virgula")
    return linha, sujeiras


def montar_arquivos(rng, pedidos, referencia):
    dia_atrasado = referencia - dt.timedelta(days=JANELA_ATRASO_DIAS)
    dia_fora_janela = referencia - dt.timedelta(days=10)
    dia_reenvio = referencia - dt.timedelta(days=15)

    arquivos = defaultdict(list)
    registros = []
    for pedido in pedidos:
        dia = pedido["data"]
        chegada = dia
        nome = f"itens_pedido_{dia.isoformat()}.csv"
        if dia == dia_atrasado and rng.random() < FRACAO_LOTE_ATRASADO:
            chegada = referencia
            nome = f"itens_pedido_atrasados_{dia.isoformat()}.csv"
        elif dia == dia_fora_janela and rng.random() < FRACAO_LOTE_FORA_JANELA:
            chegada = referencia
            nome = f"itens_pedido_atrasados_{dia.isoformat()}.csv"
        for item in pedido["itens"]:
            linha, sujeiras = sujar_item(rng, pedido, item)
            copias = 2 if rng.random() < TAXA_DUPLICATA_NO_ARQUIVO else 1
            for copia in range(copias):
                arquivos[(chegada, nome)].append(linha)
                registros.append({
                    "item": item, "pedido": pedido, "chegada": chegada,
                    "arquivo": nome, "sujeiras": sujeiras, "copia": copia,
                })

    original = (dia_reenvio, f"itens_pedido_{dia_reenvio.isoformat()}.csv")
    reenvio = (dia_reenvio + dt.timedelta(days=1), f"itens_pedido_reenvio_{dia_reenvio.isoformat()}.csv")
    arquivos[reenvio] = list(arquivos[original])
    for r in [r for r in registros if (r["chegada"], r["arquivo"]) == original]:
        registros.append({**r, "chegada": reenvio[0], "arquivo": reenvio[1], "copia": 1})

    for chave in arquivos:
        rng.shuffle(arquivos[chave])
    planta = {
        "dia_lote_atrasado_na_janela": dia_atrasado.isoformat(),
        "dia_lote_fora_da_janela": dia_fora_janela.isoformat(),
        "dia_arquivo_reenviado": dia_reenvio.isoformat(),
        "chegada_dos_lotes_atrasados": referencia.isoformat(),
        "chegada_do_reenvio": reenvio[0].isoformat(),
    }
    return arquivos, registros, planta


def gravar_raw(saida, arquivos):
    raiz = saida / "raw" / "itens_pedido"
    tamanhos = {}
    for (chegada, nome), linhas in sorted(arquivos.items()):
        pasta = raiz / f"dt={chegada.isoformat()}"
        pasta.mkdir(parents=True, exist_ok=True)
        caminho = pasta / nome
        with caminho.open("w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, fieldnames=COLUNAS, lineterminator="\n")
            escritor.writeheader()
            escritor.writerows(linhas)
        tamanhos[f"dt={chegada.isoformat()}/{nome}"] = caminho.stat().st_size
    return tamanhos


def motivo_descarte(registro):
    if "quantidade_invalida" in registro["sujeiras"]:
        return "quantidade_invalida"
    if "preco_invalido" in registro["sujeiras"]:
        return "preco_invalido"
    return None


def conferencia_esperada(registros, modo, dias_backfill=()):
    descartes = defaultdict(int)
    validos = []
    for r in registros:
        motivo = motivo_descarte(r)
        if motivo:
            descartes[motivo] += 1
        else:
            validos.append(r)
    if modo == "diaria":
        aceitos = [r for r in validos if 0 <= (r["chegada"] - r["pedido"]["data"]).days <= JANELA_ATRASO_DIAS]
        fora = len(validos) - len(aceitos)
    else:
        alvo = set(dias_backfill)
        aceitos = [r for r in validos if r["pedido"]["data"].isoformat() in alvo and r["chegada"] >= r["pedido"]["data"]]
        fora = 0
    unicos = {}
    for r in sorted(aceitos, key=lambda r: (r["chegada"], r["arquivo"])):
        unicos.setdefault(r["item"]["item_id"], r)
    return {
        "linhas_lidas_da_raw": len(registros),
        "descartes": dict(sorted(descartes.items())),
        "fora_da_janela": fora,
        "duplicatas_removidas": len(aceitos) - len(unicos),
        "linhas_gravadas_neste_run": len(unicos),
        "particoes_gravadas_neste_run": len({r["pedido"]["data"] for r in unicos.values()}),
    }, unicos


def resposta(unicos, referencia):
    inicio = referencia - dt.timedelta(days=JANELA_PERGUNTA_DIAS - 1)
    receita = defaultdict(Decimal)
    pedidos = defaultdict(set)
    for r in unicos.values():
        dia = r["pedido"]["data"]
        if not (inicio <= dia <= referencia) or r["pedido"]["status"] == "cancelado":
            continue
        cat = r["item"]["categoria"]
        receita[cat] += r["item"]["preco_unitario"] * r["item"]["quantidade"]
        pedidos[cat].add(r["pedido"]["pedido_id"])
    linhas = []
    for cat in sorted(receita, key=lambda c: receita[c], reverse=True):
        n = len(pedidos[cat])
        linhas.append({
            "categoria": cat,
            "receita_30d": f"{receita[cat]:.2f}",
            "pedidos_30d": n,
            "ticket_medio_pedido": f"{(receita[cat] / n).quantize(CENTAVO, ROUND_HALF_UP):.2f}",
        })
    return {"periodo": [inicio.isoformat(), referencia.isoformat()], "linhas": linhas}


def tabela_trusted(unicos_diaria, unicos_backfill, dias_backfill):
    tabela = {k: v for k, v in unicos_diaria.items() if v["pedido"]["data"].isoformat() not in dias_backfill}
    tabela.update(unicos_backfill)
    return tabela


def perfil_trusted(tabela):
    por_dt = defaultdict(int)
    pedidos_status = {}
    receita_total = Decimal(0)
    receita_cancelada = Decimal(0)
    for r in tabela.values():
        por_dt[r["pedido"]["data"].isoformat()] += 1
        pedidos_status[r["pedido"]["pedido_id"]] = r["pedido"]["status"]
        valor = r["item"]["preco_unitario"] * r["item"]["quantidade"]
        receita_total += valor
        if r["pedido"]["status"] == "cancelado":
            receita_cancelada += valor
    itens_cancelados = sum(1 for r in tabela.values() if r["pedido"]["status"] == "cancelado")
    pedidos_cancelados = sum(1 for s in pedidos_status.values() if s == "cancelado")
    return {
        "linhas": len(tabela),
        "particoes": len(por_dt),
        "pedidos_distintos": len(pedidos_status),
        "valor_total_itens": f"{receita_total:.2f}",
        "itens_cancelados": itens_cancelados,
        "pct_itens_cancelados": round(100 * itens_cancelados / len(tabela), 2),
        "pedidos_cancelados": pedidos_cancelados,
        "pct_pedidos_cancelados": round(100 * pedidos_cancelados / len(pedidos_status), 2),
        "valor_cancelado": f"{receita_cancelada:.2f}",
        "pct_valor_cancelado": round(float(100 * receita_cancelada / receita_total), 2),
        "linhas_por_dt": dict(sorted(por_dt.items())),
    }


def contar_sujeiras(registros):
    contagem = defaultdict(int)
    for r in registros:
        for s in r["sujeiras"]:
            contagem[s] += 1
    return dict(sorted(contagem.items()))


def main(argv=None):
    p = argparse.ArgumentParser(description="Gera o raw determinístico de itens_pedido (farmácia online).")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--data-referencia", default=DATA_REFERENCIA_PADRAO)
    p.add_argument("--dias", type=int, default=60)
    a = p.parse_args(argv)

    referencia = dt.date.fromisoformat(a.data_referencia)
    rng = random.Random(a.seed)
    pedidos = gerar_pedidos(rng, referencia, a.dias)
    arquivos, registros, planta = montar_arquivos(rng, pedidos, referencia)
    tamanhos = gravar_raw(a.saida, arquivos)

    dias_backfill = [planta["dia_lote_fora_da_janela"]]
    diaria, unicos_diaria = conferencia_esperada(registros, "diaria")
    backfill, unicos_backfill = conferencia_esperada(registros, "backfill", dias_backfill)
    apos_diaria = unicos_diaria
    apos_backfill = tabela_trusted(unicos_diaria, unicos_backfill, set(dias_backfill))

    manifesto = {
        "seed": a.seed,
        "data_referencia": referencia.isoformat(),
        "dias": a.dias,
        "janela_atraso_dias": JANELA_ATRASO_DIAS,
        "dias_backfill": dias_backfill,
        "problemas_plantados": planta,
        "raw": {
            "arquivos": len(tamanhos),
            "bytes": sum(tamanhos.values()),
            "linhas": len(registros),
            "pedidos_gerados": len(pedidos),
            "itens_gerados": sum(len(x["itens"]) for x in pedidos),
            "sujeiras_por_linha": contar_sujeiras(registros),
            "linhas_duplicadas_no_mesmo_arquivo": sum(1 for r in registros if r["copia"] == 1 and "reenvio" not in r["arquivo"]),
            "linhas_do_reenvio": sum(1 for r in registros if "reenvio" in r["arquivo"]),
            "tamanho_por_arquivo": tamanhos,
        },
        "esperado": {
            "carga_diaria": diaria,
            "backfill": backfill,
            "trusted_apos_carga_diaria": perfil_trusted(apos_diaria),
            "trusted_apos_backfill": perfil_trusted(apos_backfill),
            "resposta_apos_carga_diaria": resposta(apos_diaria, referencia),
            "resposta_final": resposta(apos_backfill, referencia),
        },
    }
    (a.saida / "manifesto.json").write_text(json.dumps(manifesto, indent=2, ensure_ascii=False), encoding="utf-8")
    r = manifesto["raw"]
    print(f"raw: {r['arquivos']} arquivos, {r['linhas']} linhas, {r['bytes']} bytes em {a.saida / 'raw'}")
    print(f"trusted esperada: {manifesto['esperado']['trusted_apos_backfill']['linhas']} itens")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
