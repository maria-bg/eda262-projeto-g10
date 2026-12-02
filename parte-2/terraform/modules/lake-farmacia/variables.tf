variable "prefixo" { type = string }
variable "sufixo_ambiente" { type = string }
variable "sufixo_bucket" { type = string }
variable "regiao" { type = string }
variable "scripts_dir" { type = string }
variable "sql_dir" { type = string }
variable "data_referencia" { type = string }
variable "janela_atraso_dias" { type = number }
variable "modo_escrita" { type = string }
variable "chave_dedup" { type = string }
variable "projecao_inicio" { type = string }
variable "projecao_fim" { type = string }
variable "meta_bytes_refined" { type = number }
variable "meta_bytes_trusted" { type = number }
variable "colunas_ocultas_analista" { type = list(string) }
variable "glue_workers" { type = number }
variable "glue_timeout_minutos" { type = number }

variable "teto_bytes_workgroup" {
  type = object({
    engenharia = number
    analista   = number
    negocio    = number
  })
}
