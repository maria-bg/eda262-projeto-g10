# DECISOES.md · Grupo 10 · Farmácia online

| Item | Valor |
|---|---|
| Cenário (slug) | `farmacia-online` |
| Pergunta de negócio | Quais categorias de produto geraram mais receita nos últimos 30 dias, e qual o ticket médio por categoria? |
| Data de referência (fixa) | `2026-11-30` → período `2026-11-01` a `2026-11-30` (30 dias) |
| Entrega | Parte 2 (AV2), branch `main`, tag `av2-entrega` |
| Região / workspace | `us-east-1` / `prod` |

**De onde vêm os números.** Os números marcados como *medido local* saem de `parte-2/local/validar_local.py`, que roda os **mesmos scripts Glue** (`parte-2/terraform/scripts/*.py`) em PySpark 3.3.4 (o Spark do Glue 4.0) e o **mesmo SQL do Athena** (`parte-2/sql/*.sql`) em DuckDB, sobre a massa determinística de `parte-2/scripts/gerar_dados.py` (seed 42), conferindo cada número contra a verdade do gerador (17/17 PASSA em `evidencias/local/00-resumo-validacao-local.md`). Os números *medido AWS* vêm da execução real do `parte-2/executar-tudo-e-coletar-evidencias.sh` em 02/12/2026, numa conta AWS nova (a conta da disciplina estava fora do ar), com **13/13 PASSA no `verifica.sh` e destroy sem recurso órfão** (`evidencias/aws/RESUMO.md`). Nessa conta os buckets ganharam o sufixo `-298003`, porque os nomes do guia ainda pertencem à conta antiga; contagens, limpeza, backfill e resposta foram idênticos aos locais.

---

## D01 · Grão

**Decisão.** Três grãos, um por camada:

| Camada | Tabela | Grão | Linhas (medido local) |
|---|---|---|---|
| raw | `eda262_g10_farmacia_raw.itens_pedido` | uma linha por linha de arquivo recebido (pode repetir item) | **305.645** |
| trusted | `eda262_g10_farmacia_trusted.itens_pedido` | **um item de pedido** | **292.817** |
| refined | `eda262_g10_farmacia_refined.receita_categoria_dia` | **uma categoria em um dia de pedido** | **300** (60 dias x 5 categorias) |

**Por quê.** O item é o menor fato que carrega categoria, quantidade e preço; agregar no pedido perderia a composição por categoria. A refined fica no grão categoria x dia, e não "30 dias prontos", porque soma entre dias sem erro (ver D05) e continua servindo se a janela mudar. Ler a resposta na refined toca **300 linhas** em vez de **292.817**.

## D02 · Chaves

| Chave | Uso | Número |
|---|---|---|
| `item_id` | chave de negócio e de deduplicação da trusted | **292.817** linhas = **292.817** `item_id` distintos |
| `pedido_id` | contagem do ticket médio (pedidos distintos) | **124.389** pedidos na trusted; **0** pedidos com itens em mais de um `dt` |
| `dt` | partição (data do pedido na trusted/refined; data de chegada na raw) | 60 partições |
| `(dt, categoria)` | chave da refined | 300 linhas, sem repetição |

**Regra de desempate da dedup.** Quando o mesmo `item_id` chega mais de uma vez, fica a **primeira chegada** (`row_number()` sobre `dt_chegada`, depois nome do arquivo). Medido local: **6.096** linhas duplicadas removidas na carga diária (1.470 linhas repetidas dentro do mesmo arquivo + 4.759 do arquivo de 2026-11-15 reenviado em 2026-11-16, menos as que já tinham sido descartadas pela limpeza ou pela janela).

## D03 · Limpeza raw → trusted (a correção principal da AV1)

Na AV1 o CSV bruto ia direto para a trusted. Agora a raw guarda o arquivo como chegou e o job Glue `eda262-g10-job-trusted` (`trusted_itens_pedido.py`) limpa:

| Problema plantado na raw | Regra na trusted | Linhas afetadas (medido local) | Destino |
|---|---|---|---|
| `categoria` com caixa/espaço diferentes (`Medicamentos`, ` higiene `) | `lower(trim(categoria))` | **18.223** | mantidas, normalizadas: **5** categorias, nenhuma grafia separada |
| `status_pagamento` com caixa/espaço diferentes | `lower(trim())` | **2.925** | mantidas |
| `produto_nome = "null"` (string) | vira `NULL` | **4.730** | mantidas |
| `data_pedido` em `DD/MM/AAAA` | convertida para `AAAA-MM-DD` (tipo `date`) | **12.387** | **mantidas, 0 descartadas** |
| `preco_unitario` com vírgula decimal | `,` → `.` e `decimal(10,2)` | **15.910** com vírgula: 15.116 válidas convertidas, 794 eram `0,00` | mantidas / descartadas |
| `preco_unitario` vazio, `0`, `0,00` ou negativo | descarte | **3.078** | descartadas |
| `quantidade` `0`, negativa, vazia ou por extenso (`dois`) | descarte | **3.642** | descartadas |
| mesmo `item_id` repetido | dedup por `item_id` (D02) | **6.096** | removidas |
| chegada mais de 3 dias depois do pedido | janela de atraso (D11) | **1.429** | ficam para o backfill (D12) |

Conta fechada da carga diária: 305.645 lidas − 3.078 − 3.642 − 1.429 − 6.096 = **291.400** gravadas. Depois do backfill: **292.817**. A conferência do job relê a tabela e falha o job se `linhas ≠ item_id distintos`, se algum pedido cair em dois `dt` ou se aparecerem mais de 5 categorias.

## D04 · Cancelados

**Decisão.** Itens cancelados **ficam na trusted** (são fatos válidos e servem para auditoria) e **saem da receita** na refined (`receita` = pago + pendente; `receita_cancelada` em coluna separada).

| Medida (medido local) | Valor |
|---|---|
| Pedidos cancelados na trusted | **9.911 de 124.389 = 7,97%** |
| Itens cancelados | **23.711 de 292.817 = 8,10%** |
| Valor cancelado | **R$ 1.621.564,50 = 8,11%** do valor dos itens |
| Pedidos cancelados no período da pergunta | **5.195 de 65.517 = 7,93%** |

Sem essa exclusão, a receita de 30 dias de dermocosméticos seria R$ 3.386.203,20 em vez de **R$ 3.107.203,40** (8,98% a mais).

## D05 · Ticket médio por pedido, não por item

**Decisão.** `ticket médio da categoria = SUM(receita) / COUNT(DISTINCT pedido_id)`, contando os pedidos não cancelados que têm ao menos um item da categoria. Na refined isso vira `SUM(receita) / SUM(pedidos)`, o que só é correto porque **cada pedido tem uma única data** (conferido: **0** pedidos em mais de um `dt`), então os pedidos distintos de dias diferentes não se repetem.

O erro da AV1 era `AVG(quantidade * preco)`, a média por item. Diferença medida no período:

| Categoria | Receita 30d | Itens | Pedidos | Ticket por item (AV1, errado) | **Ticket por pedido (AV2)** |
|---|---|---|---|---|---|
| dermocosmeticos | R$ 3.107.203,40 | 22.706 | 19.659 | R$ 136,85 | **R$ 158,06** |
| equipamentos | R$ 2.212.516,30 | 14.360 | 13.225 | R$ 154,07 | **R$ 167,30** |
| vitaminas | R$ 1.822.206,60 | 23.001 | 19.915 | R$ 79,22 | **R$ 91,50** |
| medicamentos | R$ 1.592.905,10 | 47.613 | 35.239 | R$ 33,46 | **R$ 45,20** |
| higiene | R$ 938.184,40 | 34.052 | 27.358 | R$ 27,55 | **R$ 34,29** |

Um pedido com itens de duas categorias conta no ticket das duas: a pergunta é "quanto um pedido que leva a categoria gasta nela".

## D06 · Data de referência fixa

**Decisão.** Nenhum `CURRENT_DATE`, `now()` ou `datetime.now()` decide dado ou resposta. A data `2026-11-30` está em `var.data_referencia` (Terraform), no argumento `--DATA_REFERENCIA` do job refined, no parâmetro `data_referencia` da tabela refined e no gerador (`--data-referencia`). O período `2026-11-01` a `2026-11-30` é calculado no IaC (`timeadd(..., "-696h")`) e injetado no SQL das *named queries*.

**Número.** Duas gerações seguidas produziram os **63 arquivos byte a byte iguais** (SHA-256); o teste `terraform test` verifica que nenhuma consulta contém `CURRENT_DATE` ou `NOW()`. Na AV1 a contagem mudava conforme o dia; agora a resposta é a mesma em qualquer dia e conta.

## D07 · Partição

| Camada | Chave | Por quê | Número (medido local) |
|---|---|---|---|
| raw | `dt` = **dia de chegada** do arquivo | é o que o produtor entrega; permite recarregar um dia sem mexer nos outros | 61 pastas, 63 arquivos |
| trusted | `dt` = **dia do pedido** | a pergunta filtra por data do pedido: 30 de 60 partições são lidas | 60 partições, 3.513 a 5.975 itens por dia, **1 arquivo por partição** (59 KB a 100 KB) |
| refined | `dt` = **dia do pedido** | mesma poda; backfill reescreve só o dia | 60 partições de ~2,3 KB |

**Registro das partições: partition projection** (`projection.dt.type = date`, intervalo fixo `2026-09-01,2026-12-31`), sem `MSCK REPAIR TABLE` e sem crawler: partição nova é enxergada sem passo extra, e o intervalo fixo não depende do relógio.

**Descartado:** particionar também por `categoria`. Com 5 categorias seriam 300 arquivos de ~17 KB na trusted (problema de arquivos pequenos) para uma pergunta que agrega todas as categorias e nunca filtra por uma.

## D08 · Formato

| Camada | Formato | Tamanho (medido local) |
|---|---|---|
| raw | CSV com cabeçalho (`OpenCSVSerde`, todas as colunas `string`) | **28.909.935 B** (27,6 MiB) |
| trusted | Parquet + Snappy, tipado (`int`, `decimal(10,2)`, `decimal(12,2)`, `date`) | **4.986.925 B** (**5,8x menor**) |
| refined | Parquet + Snappy | **138.465 B** |

O Parquet deixa o Athena ler só as colunas da consulta: a pergunta na trusted usa 4 de 11 colunas; na amostra de um dia, `categoria` ocupa 1.980 B e `cliente_id` 18.680 B, e a consulta não paga pelo segundo. Dinheiro em `decimal`, não `double`, para a soma de R$ 9.673.015,80 fechar no centavo com a verdade do gerador. A raw continua CSV porque é a cópia fiel do que chegou (é dela que o backfill relê).

## D09 · Custo e meta de bytes por consulta

**Metas declaradas no IaC** (`meta_bytes_refined`, `meta_bytes_trusted` em `variables.tf`; a da refined também fica no parâmetro `meta_bytes_pergunta` da tabela) e conferidas pelo `verifica.sh` (critério 8) com o `DataScannedInBytes` real:

| Consulta (mesma pergunta, mesma resposta) | Perfil / workgroup | Estimativa local (rodapé + colunas lidas) | **Medido AWS (DataScannedInBytes)** | Meta |
|---|---|---|---|---|
| `pergunta_raw.sql` (limpa o CSV em SQL) | engenharia | 28.909.935 B | <!--aws:bytes_raw-->**28.909.935 B** (US$ 0,00014455)<!--/aws--> | linha de base |
| `pergunta_trusted.sql` | analista | 900.501 B | <!--aws:bytes_trusted-->**821.149 B** (US$ 0,00005243)<!--/aws--> | **≤ 3.145.728 B (3 MiB)** |
| `pergunta_refined.sql` | negocio | 53.092 B | <!--aws:bytes_refined-->**6.764 B** (US$ 0,00005243)<!--/aws--> | **≤ 131.072 B (128 KiB)** |

- **Como a meta foi escolhida.** O limite superior é ler os 30 arquivos inteiros do período: 2.625.699 B na trusted e 69.203 B na refined (medido local). As metas ficam acima desse pior caso, então passam mesmo se o Athena contar arquivo inteiro, e ainda assim ficam 9x (trusted) e 220x (refined) abaixo da raw.
- **Redução medida.** raw → trusted **32,1x** (local) / <!--aws:reducao_trusted-->**35,2**<!--/aws-->x (AWS); raw → refined **544,5x** (local) / <!--aws:reducao_refined-->**4.274,1**<!--/aws-->x (AWS).
- **Custo em dólar.** Athena cobra US$ 5,00 por TB com mínimo de 10 MB por consulta: a pergunta na refined custa **US$ 0,0000524** (o mínimo); na raw, US$ 0,000145. Com 1.000 consultas por dia, refined = US$ 0,05/dia; raw = US$ 0,14/dia, e a diferença cresce linearmente com o histórico, porque a raw não tem poda por data do pedido.
- **Teto por workgroup** (`bytes_scanned_cutoff_per_query`, `enforce = true`): negocio **10 MiB** (o mínimo do Athena), analista 100 MiB, engenharia 1 GiB. Um analista de negócio não consegue disparar uma varredura cara por engano.
- Execução medida na AWS em <!--aws:data_execucao-->**2026-12-02T05:28:23Z** (conta ...8003)<!--/aws-->; tempo do motor na refined: <!--aws:tempo_refined_ms-->**735**<!--/aws--> ms.

## D10 · Idempotência

**Decisão.** `mode("overwrite")` com `spark.sql.sources.partitionOverwriteMode = dynamic` (cada execução troca só as partições `dt` que ela escreve) + dedup por `item_id` (D02). Job bookmark desligado: quem decide o que reprocessar é a janela e o `--DIAS`, não o estado do Glue.

| Prova (medido local) | Execução 1 | Execução 2 |
|---|---|---|
| Carga diária (`--DIAS todos`) | 291.400 linhas | **291.400** (mesmas 60 contagens por `dt`, mesmo valor total) |
| Backfill de `dt=2026-11-20` | 292.817 linhas | **292.817** |
| Refined completa | 300 linhas | **300** (mesma resposta) |
| **Antiprova** com `MODO=append` | 291.400 | **582.800** (duplicou tudo) |

Na AWS o `verifica.sh` compara os relatórios das duas últimas execuções gravados pelo próprio job em `s3://eda262-g10-artefatos/relatorios/` e, com `--reexecutar`, roda o pipeline inteiro de novo e compara o retrato no Athena antes e depois. Resultado AWS: <!--aws:verifica-->**13 PASSA, 0 FALHA** em `evidencias/aws/08-verifica.txt`<!--/aws-->.

## D11 · Janela de atraso

**Decisão.** `janela_atraso_dias = 3`: a carga diária aceita itens que chegam até 3 dias depois do pedido.

- Lote de **2026-11-27** chegando em **2026-11-30** (atraso 3): aceito, entra sozinho na carga diária.
- Lote de **2026-11-20** chegando em **2026-11-30** (atraso 10): **1.429** linhas ficam fora da janela e só o backfill recupera.

**Trade-off.** A janela é o prazo de **aceite automático**: até 3 dias de atraso o item entra sozinho na carga diária; acima disso ele fica em `fora_da_janela` no relatório e só entra por um backfill explícito e auditado. Uma janela maior aceitaria em silêncio correções tardias em dias já publicados e consumidos. Simplificação didática assumida: com `--DIAS todos` a carga diária relê a raw inteira e reescreve as 60 partições, o que custa pouco com 28,9 MB; em produção ela processaria só as partições dos últimos dias de chegada.

## D12 · Backfill de uma partição

**Decisão.** `parte-2/backfill.sh 2026-11-20` roda o mesmo job com `--DIAS 2026-11-20`: relê a raw inteira, pega só os itens com `dt = 2026-11-20` **chegados com qualquer atraso**, deduplica e sobrescreve só essa pasta; em seguida o job refined recalcula só esse dia.

| Medida (medido local) | Valor |
|---|---|
| `dt=2026-11-20` antes → depois | **4.177 → 5.594** itens (+1.417 itens do lote atrasado; o job removeu 28 linhas repetidas do dia) |
| Outras 59 partições da trusted | **59 de 59 com SHA-256 idêntico** antes e depois |
| Segunda execução do backfill | 292.817 = 292.817 linhas |
| Efeito na resposta | receita de 30 dias **+R$ 89.943,60** (0,93%); dermocosméticos R$ 3.077.252,40 → **R$ 3.107.203,40** |

Na AWS o `backfill.sh` compara `Key`, `ETag` e `LastModified` de todos os arquivos Parquet fora da partição antes e depois, e o `verifica.sh` (critério 7) confere a contagem da partição no Athena. **Cuidado operacional documentado:** se a carga diária completa rodar de novo depois de um backfill, ela regrava `dt=2026-11-20` só com o que está na janela; por isso o `rodar-jobs.sh tudo` sempre executa diária → backfill → refined, nessa ordem, e o `verifica.sh --reexecutar` prova que essa sequência é idempotente.

## D13 · Governança: permissão por camada com Lake Formation

**Decisão.** Um database por camada, os três buckets registrados no Lake Formation com um papel próprio (`eda262-g10-lakeformation`, sem papel vinculado ao serviço que sobraria após o destroy), `IAM_ALLOWED_PRINCIPALS` revogado em cada database e `CreateTableDefaultPermissions = []` (as tabelas já nascem sem acesso implícito, padrão do Exercício 06).

| Perfil (papel IAM) | raw | trusted | refined | S3 direto |
|---|---|---|---|---|
| `eda262-g10-engenharia` | lê | lê | lê | não |
| `eda262-g10-analista` | **negado** | lê **sem `cliente_id`** (10 de 11 colunas) | lê | não |
| `eda262-g10-negocio` | **negado** | **negado** | lê | **negado** |

Cada perfil só usa o próprio workgroup (política IAM restrita ao ARN do workgroup). `cliente_id` é o único identificador de pessoa; o analista ainda vê `pedido_id` e `item_id` para rastrear reclamação. A refined não tem identificador nenhum. O `verifica.sh` (critério 10) prova acesso permitido **e** negado assumindo cada papel; contrato da refined no catálogo: descrição, dono, grão, atualização, data de referência e comentário em todas as colunas (critério 11).

## D14 · Infraestrutura (Terraform)

- **Módulo** `parte-2/terraform/modules/lake-farmacia`, chamado por `parte-2/terraform/main.tf`. **Schema declarado** em `aws_glue_catalog_table` (9, 11 e 7 colunas com comentário), **nenhum crawler**.
- **Backend remoto** S3 (`eda262-g10-terraform-state`, versionado e criptografado) + DynamoDB (`eda262-g10-terraform-locks`), criados pelo `bootstrap/`. Configuração por `backend.hcl` (fora do Git).
- **Workspace obrigatório**: o `output "workspace"` tem `precondition` que recusa `default`. `prod` usa os nomes exatos do guia; `dev` acrescenta `-dev`.
- **Destroy limpo**: `force_destroy = true` em todos os buckets (inclusive o de state) e nos workgroups; `terraform destroy` + `verifica.sh --pos-destroy` procuram qualquer bucket, database, job, crawler, workgroup, papel, política ou registro do Lake Formation com prefixo `eda262-g10-`. Resultado AWS: <!--aws:pos_destroy-->**PASSA**, `09-verifica-pos-destroy.txt`; `10-verifica-pos-destroy-com-bootstrap.txt`<!--/aws-->.
- **Nomes e tags**: prefixo `eda262-g10-` e buckets `eda262-g10-lake-{raw,trusted,refined}`; `default_tags` no provider põem `turma = eda262`, `grupo = g10`, `projeto = engenharia-de-dados` em todo recurso que aceita tag. `sufixo_bucket` (vazio por padrão) só existe para conta alternativa onde o nome global já pertence a outra conta. Recursos criados no apply: <!--aws:recursos_apply-->**63** (`evidencias/aws/04-terraform-apply.txt`)<!--/aws-->.
- **Testes do IaC sem AWS**: `terraform fmt`, `terraform validate` e 6 testes `terraform test` com provider simulado (nomes, sufixo, SQL com data fixa, matriz do Lake Formation, validações) passam.
- **Custo do Glue**: 2 workers G.1X, timeout 15 min, sem retry; o pipeline completo do orquestrador são 8 execuções.

## Resposta da pergunta de negócio

Período **2026-11-01 a 2026-11-30**, receita sem cancelados, ticket = receita / pedidos distintos. Igual nas três camadas e igual à verdade do gerador (medido local; na AWS, critério 9 do `verifica.sh`).

| # | Categoria | Receita 30 dias | Pedidos | Ticket médio por pedido |
|---|---|---|---|---|
| 1 | dermocosmeticos | **R$ 3.107.203,40** | 19.659 | R$ 158,06 |
| 2 | equipamentos | R$ 2.212.516,30 | 13.225 | **R$ 167,30** |
| 3 | vitaminas | R$ 1.822.206,60 | 19.915 | R$ 91,50 |
| 4 | medicamentos | R$ 1.592.905,10 | 35.239 | R$ 45,20 |
| 5 | higiene | R$ 938.184,40 | 27.358 | R$ 34,29 |

Dermocosméticos lidera a receita; equipamentos tem o maior ticket (poucos itens caros por pedido); medicamentos tem o maior volume de pedidos e ticket baixo.

## Correções do feedback da AV1

| Feedback da AV1 | Onde foi corrigido |
|---|---|
| CSV bruto ia direto para a trusted | raw → trusted → refined com job Glue (D03) |
| Ticket médio por item | ticket por pedido (D05) |
| `CURRENT_DATE` / `datetime.now()` | data de referência fixa (D06); `scripts/gerar_dados.py` da AV1 também fixado |
| Massa de 386 linhas descrita como ~500 | 305.645 linhas raw, todas as contagens conferidas contra o manifesto do gerador (D01, D03) |
| Sem workspace | workspace obrigatório (D14) |
| Sem `force_destroy` | todos os buckets (D14) |
| `bootstrap/terraform.tfstate` versionado | removido do Git; o bootstrap usa um workspace local por conta |
| Cancelados na receita sem medir | excluídos e medidos: 7,97% dos pedidos (D04) |

## Mapa de evidências

| Evidência | Arquivo |
|---|---|
| Validação local (17 critérios) | `evidencias/local/00-resumo-validacao-local.md` e `01` a `08` |
| `terraform validate` / `terraform test` | `evidencias/local/09-terraform.txt` |
| Orquestrador completo contra o simulador local de AWS | `evidencias/local/simulacao-aws/` |
| Execução real na AWS (apply, jobs, Athena com bytes e custo, verifica, destroy) | `evidencias/aws/` (gravado pelo orquestrador) |
