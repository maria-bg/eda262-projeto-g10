locals {
  sufixo_ambiente = terraform.workspace == "prod" ? "" : "-${terraform.workspace}"
}

module "lake_farmacia" {
  source = "./modules/lake-farmacia"

  prefixo         = "${var.turma}-${var.grupo}"
  sufixo_ambiente = local.sufixo_ambiente
  sufixo_bucket   = var.sufixo_bucket
  regiao          = var.regiao

  scripts_dir = "${path.module}/scripts"
  sql_dir     = "${path.module}/../sql"

  data_referencia          = var.data_referencia
  janela_atraso_dias       = var.janela_atraso_dias
  modo_escrita             = var.modo_escrita
  chave_dedup              = var.chave_dedup
  projecao_inicio          = var.projecao_inicio
  projecao_fim             = var.projecao_fim
  teto_bytes_workgroup     = var.teto_bytes_workgroup
  meta_bytes_refined       = var.meta_bytes_refined
  meta_bytes_trusted       = var.meta_bytes_trusted
  colunas_ocultas_analista = var.colunas_ocultas_analista
  glue_workers             = var.glue_workers
  glue_timeout_minutos     = var.glue_timeout_minutos
}
