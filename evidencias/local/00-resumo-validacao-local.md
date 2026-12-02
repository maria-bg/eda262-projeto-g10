# Validação local (sem AWS)

Gerado por `parte-2/local/validar_local.py` (PySpark 3.3.4, mesmo Spark do Glue 4.0; DuckDB para o SQL do Athena).
Data de referência fixa: `2026-11-30`. Seed: `42`. Duração: 37 s.

| Resultado | Critério | Detalhe |
|---|---|---|
| PASSA | gerador determinístico | duas gerações com seed 42 e data 2026-11-30 produziram arquivos byte a byte iguais |
| PASSA | verificacao/esperado.json do verifica.sh = manifesto do gerador | parte-2/verificacao/esperado.json confere com o manifesto desta geração |
| PASSA | limpeza raw -> trusted bate com o manifesto | lidas=305645 descartes={'preco_invalido': 3078, 'quantidade_invalida': 3642} fora_janela=1429 duplicatas=6096 gravadas=291400 |
| PASSA | trusted após carga diária = verdade do gerador | 291400 itens, 60 partições, valor 19888091.40 |
| PASSA | categorias normalizadas sem separar grafias | 5 categorias distintas: ['dermocosmeticos', 'equipamentos', 'higiene', 'medicamentos', 'vitaminas'] |
| PASSA | datas DD/MM/AAAA convertidas, não descartadas | 12387 datas convertidas, 0 descartadas |
| PASSA | idempotência da carga diária (2 execuções) | execução 1 = 291400 linhas, execução 2 = 291400 linhas |
| PASSA | antiprova: append duplica na 2ª execução | append: 291400 -> 582800 linhas |
| PASSA | backfill recupera a partição sem tocar as demais | dt=2026-11-20: 4177 -> 5594 (+1417); 59 de 59 outras partições com sha256 idêntico |
| PASSA | backfill idempotente (2 execuções) | 292817 = 292817 linhas; esperado 292817 |
| PASSA | cancelados medidos | 9911 pedidos cancelados (7.97%), 23711 itens (8.1%) |
| PASSA | idempotência da refined (2 execuções) | 300 linhas (dt x categoria) nas duas execuções |
| PASSA | resposta da refined (Spark) = verdade do gerador | dermocosmeticos R$ 3107203.40 / 19659 pedidos = 158.06; equipamentos R$ 2212516.30 / 13225 pedidos = 167.30; vitaminas R$ 1822206.60 / 19915 pedidos = 91.50; medicamentos R$ 1592905.10 / 35239 pedidos = 45.20; higiene R$ 938184.40 / 27358 pedidos = 34.29 |
| PASSA | SQL oficial pergunta_refined.sql responde certo (DuckDB) | 5 categorias, top = dermocosmeticos |
| PASSA | SQL oficial pergunta_trusted.sql responde certo (DuckDB) | 5 categorias, top = dermocosmeticos |
| PASSA | SQL oficial pergunta_raw.sql responde certo (DuckDB) | 5 categorias, top = dermocosmeticos |
| PASSA | bytes estimados: refined < trusted < raw | raw 28909935 B, trusted 900501 B, refined 53092 B |

**17 PASSA / 0 FALHA**
