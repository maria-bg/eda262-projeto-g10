data "aws_caller_identity" "atual" {}

locals {
  nome      = "${var.prefixo}%s${var.sufixo_ambiente}"
  banco     = "${replace(var.prefixo, "-", "_")}_farmacia_%s${replace(var.sufixo_ambiente, "-", "_")}"
  conta     = data.aws_caller_identity.atual.account_id
  camadas   = toset(["raw", "trusted", "refined"])
  perfis    = toset(["engenharia", "analista", "negocio"])
  inicio_30 = formatdate("YYYY-MM-DD", timeadd("${var.data_referencia}T00:00:00Z", "-696h"))

  buckets = {
    raw            = "${format(local.nome, "-lake-raw")}${var.sufixo_bucket}"
    trusted        = "${format(local.nome, "-lake-trusted")}${var.sufixo_bucket}"
    refined        = "${format(local.nome, "-lake-refined")}${var.sufixo_bucket}"
    artefatos      = "${format(local.nome, "-artefatos")}${var.sufixo_bucket}"
    athena_results = "${format(local.nome, "-athena-results")}${var.sufixo_bucket}"
  }

  projecao = {
    "projection.enabled"          = "true"
    "projection.dt.type"          = "date"
    "projection.dt.format"        = "yyyy-MM-dd"
    "projection.dt.range"         = "${var.projecao_inicio},${var.projecao_fim}"
    "projection.dt.interval"      = "1"
    "projection.dt.interval.unit" = "DAYS"
  }

  parquet = {
    input  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"
    serde  = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
  }

  colunas_raw = [
    ["pedido_id", "Identificador do pedido, como veio do export."],
    ["item_id", "Identificador do item, chave de deduplicação."],
    ["produto_nome", "Nome do produto; pode vir como a string null."],
    ["categoria", "Categoria com caixa e espaços inconsistentes."],
    ["quantidade", "Texto: pode vir 0, negativo, vazio ou por extenso."],
    ["preco_unitario", "Texto: pode vir com vírgula decimal, vazio ou <= 0."],
    ["data_pedido", "Texto: AAAA-MM-DD ou DD/MM/AAAA."],
    ["status_pagamento", "pago, pendente ou cancelado, com caixa inconsistente."],
    ["cliente_id", "Identificador do cliente (dado pessoal)."],
  ]

  colunas_trusted = [
    ["pedido_id", "string", "Identificador do pedido."],
    ["item_id", "string", "Identificador do item; chave única da tabela."],
    ["produto_nome", "string", "Nome do produto; NULL quando o export trouxe a string null."],
    ["categoria", "string", "Categoria normalizada com lower(trim()): medicamentos, higiene, dermocosmeticos, vitaminas, equipamentos."],
    ["quantidade", "int", "Unidades do item; sempre > 0."],
    ["preco_unitario", "decimal(10,2)", "Preço unitário em BRL; vírgula convertida, sempre > 0."],
    ["valor_item", "decimal(12,2)", "quantidade x preco_unitario, em BRL."],
    ["data_pedido", "date", "Data do pedido; DD/MM/AAAA convertida para AAAA-MM-DD."],
    ["status_pagamento", "string", "pago, pendente ou cancelado (minúsculo)."],
    ["cliente_id", "string", "Identificador do cliente; oculto para o perfil analista."],
    ["dt_chegada", "string", "Dia em que o arquivo chegou na raw (linhagem e janela de atraso)."],
  ]
}
