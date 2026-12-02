# eda262-projeto-g10 · Farmácia online

**Grupo** g10 · **Turma** eda262 · **Região** us-east-1 · **Cenário** `farmacia-online`

> Quais categorias de produto geraram mais receita nos últimos 30 dias, e qual o ticket médio por categoria?

Data de referência fixa: **2026-11-30** (período 2026-11-01 a 2026-11-30). As decisões de engenharia, com os números medidos, estão em [`DECISOES.md`](DECISOES.md).

| Parte | Pasta | O que tem |
|---|---|---|
| Parte 1 (AV1) | `parte-1/`, `scripts/`, `dados/` | bucket trusted + Athena sobre CSV (versão corrigida: `force_destroy`, data fixa, ticket por pedido) |
| **Parte 2 (AV2)** | `parte-2/` | lake raw → trusted → refined com Glue, Athena, Lake Formation, idempotência e backfill |
| Compartilhado | `bootstrap/`, `verificacao/`, `evidencias/` | backend remoto, script de aceite, evidências |

## Arquitetura da Parte 2

```
gerar_dados.py (seed 42)       Glue job trusted                 Glue job refined
  CSV por dia de chegada  ──▶  limpa, deduplica por item_id ──▶  receita e pedidos por
  s3://eda262-g10-lake-raw     Parquet Snappy, dt = dia do      categoria x dia
  /itens_pedido/dt=AAAA-MM-DD  pedido (eda262-g10-lake-trusted) (eda262-g10-lake-refined)
                                         │                                │
                       Glue Data Catalog (schema no Terraform, partition projection, sem crawler)
                                         │                                │
                 Lake Formation: engenharia lê tudo · analista lê trusted sem cliente_id e a refined
                                 · negocio lê só a refined (cada um com o próprio workgroup do Athena)
```

```
parte-2/
├── terraform/                    raiz: backend S3, provider com default_tags, chama o módulo
│   ├── modules/lake-farmacia/    S3, Glue (catálogo e jobs), Athena, Lake Formation, IAM
│   ├── scripts/                  jobs Glue (PySpark): trusted_itens_pedido.py, refined_receita_categoria.py
│   └── tests/plano.tftest.hcl    6 testes do IaC com provider simulado
├── sql/                          as 3 consultas da pergunta (raw, trusted, refined), usadas pelo Terraform
├── scripts/gerar_dados.py        massa determinística (60 dias, sujeira, reenvio, lote atrasado)
├── carregar-raw.sh               gera a massa e envia para a raw
├── rodar-jobs.sh                 executa os jobs Glue e mostra o relatório de cada execução
├── backfill.sh                   reprocessa uma partição dt e prova que as outras não mudaram
├── como.sh                       roda SQL no Athena assumindo um perfil (engenharia, analista, negocio)
├── executar-tudo-e-coletar-evidencias.sh   tudo de ponta a ponta, gravando em evidencias/aws/
├── verificacao/esperado.json     números esperados (verdade do gerador) usados pelo verifica.sh
└── local/                        validação sem AWS (PySpark + DuckDB) e simulador do orquestrador
verificacao/verifica.sh           script de aceite: PASSA/FALHA por critério
```

## Pré-requisitos

- AWS CLI v2 com um perfil de conta ativa, usuário ou papel IAM com `AdministratorAccess` (não o root: o root não pode ser administrador do Lake Formation).
- Terraform ≥ 1.6 (testado com 1.17; a Parte 1 aceita ≥ 1.5), Python 3.9+ (só biblioteca padrão para os scripts que falam com a AWS), bash.
- Só para a validação local: `uv`, Java 17 e o venv de `parte-2/local/preparar-ambiente.sh`.

```bash
export AWS_PROFILE=eda-grupo10      # ou o perfil da conta nova
export AWS_REGION=us-east-1
aws sts get-caller-identity
```

## Caminho rápido: um comando

```bash
AWS_PROFILE=eda-grupo10 ./parte-2/executar-tudo-e-coletar-evidencias.sh
```

Faz bootstrap → `terraform apply` no workspace `prod` → carga da raw → carga diária 2x → refined → backfill de `dt=2026-11-20` 2x → refined final → consultas por perfil → `verifica.sh` → `terraform destroy` → `verifica.sh --pos-destroy` → preenche os números AWS no `DECISOES.md`. Leva cerca de 25 minutos (8 execuções de job Glue). Cada saída fica em `evidencias/aws/`, com resumo em `evidencias/aws/RESUMO.md`.

| Opção | Efeito |
|---|---|
| `--manter` | não destrói no fim (para a demo ao vivo) |
| `--somente-destroy` | só destrói a stack e o bootstrap e roda o `verifica.sh --pos-destroy` |
| `--manter-bootstrap` | destrói a stack, mas mantém o bucket de state e a tabela de lock |
| `WORKSPACE=dev` | outro workspace; os nomes ganham `-dev` |
| `BUCKET_SUFIXO=-abc123` | sufixo nos buckets quando o nome global já é de outra conta. O padrão `auto` só usa sufixo se o nome estiver ocupado; `BUCKET_SUFIXO=` força os nomes exatos do guia |

Se algo falhar no meio, o script diz em que etapa parou; `./parte-2/executar-tudo-e-coletar-evidencias.sh --somente-destroy` limpa a conta.

## Passo a passo manual (conta limpa)

Todos os comandos partem da raiz do repositório.

### 1. Bootstrap: bucket de state e tabela de lock

```bash
terraform -chdir=bootstrap init
terraform -chdir=bootstrap workspace select -or-create conta-$(aws sts get-caller-identity --query Account --output text)
terraform -chdir=bootstrap apply            # -var sufixo_bucket=-abc123 se o nome já for de outra conta
```

Cria `eda262-g10-terraform-state` (versionado, criptografado, `force_destroy`) e `eda262-g10-terraform-locks` (DynamoDB). O state do bootstrap é local, fica em `bootstrap/terraform.tfstate.d/` (um workspace por conta) e **não vai para o Git**.

### 2. Backend e workspace da Parte 2

```bash
cp parte-2/terraform/backend.hcl.example parte-2/terraform/backend.hcl   # ajuste o bucket se usou sufixo
terraform -chdir=parte-2/terraform init -backend-config=backend.hcl
terraform -chdir=parte-2/terraform workspace select -or-create prod
```

O state fica em `s3://eda262-g10-terraform-state/env:/prod/parte-2/terraform.tfstate` com lock no DynamoDB. O workspace `default` é recusado de propósito (precondition no output `workspace`).

### 3. Administrador do Lake Formation (uma vez por conta)

```bash
./parte-2/scripts/garantir-admin-lakeformation.sh
```

Acrescenta quem está rodando aos administradores do data lake e mantém os que já existem. Sem isso o Terraform não consegue conceder permissões.

### 4. Apply

```bash
terraform -chdir=parte-2/terraform plan -out=tfplan
terraform -chdir=parte-2/terraform apply tfplan
```

Cria 5 buckets (`eda262-g10-lake-raw`, `-lake-trusted`, `-lake-refined`, `-artefatos`, `-athena-results`), 3 databases e 3 tabelas com schema declarado, 2 jobs Glue 4.0, 3 workgroups do Athena com teto de bytes, os papéis `eda262-g10-{engenharia,analista,negocio}` e as permissões do Lake Formation. Para usar sufixo de bucket: `-var sufixo_bucket=-abc123`.

### 5. Carga da raw

```bash
./parte-2/carregar-raw.sh
```

Gera a massa (63 arquivos, 305.645 linhas, 27,6 MiB) e envia para `s3://eda262-g10-lake-raw/itens_pedido/dt=<dia de chegada>/`.

### 6. Jobs: carga diária, idempotência, backfill

```bash
./parte-2/rodar-jobs.sh diaria             # raw -> trusted com janela de atraso de 3 dias
./parte-2/rodar-jobs.sh diaria             # 2ª execução: mesmas 291.400 linhas
./parte-2/rodar-jobs.sh refined            # trusted -> refined
./parte-2/backfill.sh 2026-11-20           # recupera o lote que chegou 10 dias atrasado (4.177 -> 5.594)
./parte-2/backfill.sh 2026-11-20           # 2ª execução: nada muda
```

`backfill.sh` roda o job trusted só para o dia, recalcula a refined desse dia e compara `ETag`/`LastModified` de todos os outros arquivos Parquet antes e depois (`BACKFILL OK` = nenhuma outra partição mudou). Cada job grava um relatório em `s3://eda262-g10-artefatos/relatorios/`.

### 7. Consultas por perfil

```bash
./parte-2/como.sh negocio pergunta_refined        # a resposta, lendo 6.764 B (~6,6 KiB) no Athena real
./parte-2/como.sh analista pergunta_trusted       # mesma resposta, lendo 821.149 B (~0,82 MB)
./parte-2/como.sh engenharia pergunta_raw         # mesma resposta limpando o CSV em SQL, ~28,9 MB
./parte-2/como.sh negocio "SELECT count(*) FROM eda262_g10_farmacia_trusted.itens_pedido"         # RECUSADO
./parte-2/como.sh analista "SELECT cliente_id FROM eda262_g10_farmacia_trusted.itens_pedido LIMIT 1" # RECUSADO
```

`como.sh` assume o papel, usa o workgroup do perfil e imprime `DataScannedInBytes` e o custo. As mesmas consultas existem como *named queries* nos workgroups.

### 8. Verificação

```bash
./verificacao/verifica.sh                 # critérios 0 a 12
./verificacao/verifica.sh --reexecutar    # idem, rodando o pipeline de novo para provar idempotência ao vivo
```

| # | Critério |
|---|---|
| 0 | módulo, backend S3 + DynamoDB, workspace |
| 1 | três camadas e buckets registrados no Lake Formation |
| 2 | prefixo `eda262-g10-` e as tags `turma`, `grupo`, `projeto` em todos os recursos |
| 3 | schema declarado no IaC, nenhum crawler |
| 4 | Parquet Snappy particionado por `dt` com partition projection |
| 5 | limpeza conferida no Athena |
| 6 | idempotência (2 execuções com as mesmas contagens) |
| 7 | backfill de uma partição sem alterar as outras |
| 8 | meta de bytes por consulta e teto dos workgroups |
| 9 | resposta igual nas três camadas e igual à verdade do gerador |
| 10 | Lake Formation: acesso permitido e negado por perfil |
| 11 | contrato da refined (descrição, dono, grão, comentários) |
| 12 | documentação |
| 13 | (`--pos-destroy`) nenhum recurso órfão |

### 9. Destroy

```bash
terraform -chdir=parte-2/terraform destroy
./verificacao/verifica.sh --pos-destroy
terraform -chdir=bootstrap destroy           # mesmo -var sufixo_bucket do apply, se usou
./verificacao/verifica.sh --pos-destroy --incluir-bootstrap
```

Todos os buckets têm `force_destroy = true`; não é preciso esvaziar nada à mão. Os log streams dos jobs no CloudWatch são apagados pelo orquestrador (etapa 11).

## Validação local (sem AWS)

```bash
./parte-2/local/preparar-ambiente.sh                         # venv com PySpark 3.3.4 (o Spark do Glue 4.0), DuckDB, pyarrow
export JAVA_HOME=/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home
parte-2/.venv/bin/python parte-2/local/validar_local.py      # 17 critérios, ~1 min
./parte-2/local/simular-aws.sh /tmp/eda262-g10-sim --manter  # orquestrador inteiro contra AWS simulada
```

- `validar_local.py` roda os **mesmos scripts Glue** em Spark local e o **mesmo SQL do Athena** em DuckDB, e confere tudo contra a verdade do gerador. Saída em `evidencias/local/`.
- `simular-aws.sh` troca `aws` e `terraform` por um simulador (S3 em disco, jobs PySpark reais, Athena em DuckDB, regras do Lake Formation) e roda o orquestrador de verdade. Resultado em `evidencias/local/simulacao-aws/` (13 PASSA e o critério 13 depois do destroy).
- IaC sem AWS: `TF_WORKSPACE=prod terraform -chdir=parte-2/terraform validate` e `terraform -chdir=parte-2/terraform test` (6 testes). Saída em `evidencias/local/09-terraform.txt`.

## Configuração de conta

| Parâmetro | Valor |
|---|---|
| Região | `us-east-1` |
| Bucket de state | `eda262-g10-terraform-state` (+ sufixo opcional) |
| Tabela de lock | `eda262-g10-terraform-locks` |
| Chave do state | Parte 2: `env:/prod/parte-2/terraform.tfstate`; Parte 1: `parte-1/terraform.tfstate` |
| Workspace | `prod` (nomes exatos do guia); `dev` acrescenta `-dev` |
| Tags | `turma = eda262`, `grupo = g10`, `projeto = engenharia-de-dados` (+ `ambiente`, `cenario`) |

Nunca versionamos `*.tfstate`, credenciais, `backend.hcl`, `*.auto.tfvars` nem `terraform.tfvars` (ver `.gitignore`). Duas exceções intencionais, sem segredo nenhum: `parte-1/terraform.tfvars` (só turma, grupo e região, já versionado na AV1) e `evidencias/aws/03-backend.hcl` (cópia do backend usado na execução real, com nome de bucket, chave, região e tabela de lock, guardada como evidência).

## Parte 1 (AV1, mantida como referência)

```bash
python3 scripts/gerar_dados.py                                   # 386 linhas, data fixa 2026-11-30
terraform -chdir=parte-1 init && terraform -chdir=parte-1 apply
aws s3 cp dados/itens_pedido_raw.csv s3://eda262-g10-lake-trusted/itens_pedido/itens_pedido.csv
terraform -chdir=parte-1 output -raw query_business             # consulta com data fixa e ticket por pedido
terraform -chdir=parte-1 destroy
```

A Parte 1 e a Parte 2 criam buckets com o mesmo nome (`eda262-g10-lake-trusted`, `eda262-g10-athena-results`): destrua uma antes de subir a outra.

## Apresentação

`apresentacao-parte-2-g10.pdf`, gerado por `parte-2/apresentacao/gerar_slides.py` (fonte editável `parte-2/apresentacao/apresentacao-parte-2-g10.pptx`).
