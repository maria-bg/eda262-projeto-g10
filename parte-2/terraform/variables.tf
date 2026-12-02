variable "regiao" {
  type    = string
  default = "us-east-1"
}

variable "turma" {
  type    = string
  default = "eda262"
}

variable "grupo" {
  type    = string
  default = "g10"
}

variable "projeto" {
  type    = string
  default = "engenharia-de-dados"
}

variable "sufixo_bucket" {
  type        = string
  default     = ""
  description = "Vazio na conta da disciplina. Em conta alternativa onde o nome global do bucket já existe, use algo como -a1b2c3."
  validation {
    condition     = can(regex("^(-[a-z0-9]{1,12})?$", var.sufixo_bucket))
    error_message = "Use vazio ou um hífen seguido de 1 a 12 letras minúsculas/números."
  }
}

variable "data_referencia" {
  type        = string
  default     = "2026-11-30"
  description = "Data fixa que define os últimos 30 dias da pergunta de negócio."
  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.data_referencia))
    error_message = "Formato AAAA-MM-DD."
  }
}

variable "janela_atraso_dias" {
  type    = number
  default = 3
  validation {
    condition     = var.janela_atraso_dias >= 0 && var.janela_atraso_dias <= 7
    error_message = "Entre 0 e 7 dias."
  }
}

variable "modo_escrita" {
  type    = string
  default = "sobrescrever"
  validation {
    condition     = contains(["sobrescrever", "append"], var.modo_escrita)
    error_message = "Use sobrescrever ou append."
  }
}

variable "chave_dedup" {
  type    = string
  default = "item_id"
  validation {
    condition     = contains(["item_id", "nenhuma"], var.chave_dedup)
    error_message = "Use item_id ou nenhuma."
  }
}

variable "projecao_inicio" {
  type    = string
  default = "2026-09-01"
}

variable "projecao_fim" {
  type    = string
  default = "2026-12-31"
}

variable "meta_bytes_refined" {
  type        = number
  default     = 131072
  description = "Meta de bytes lidos pela pergunta de negócio na refined (30 partições)."
}

variable "meta_bytes_trusted" {
  type        = number
  default     = 3145728
  description = "Meta de bytes lidos pela mesma pergunta calculada direto na trusted."
}

variable "teto_bytes_workgroup" {
  type = object({
    engenharia = number
    analista   = number
    negocio    = number
  })
  default = {
    engenharia = 1073741824
    analista   = 104857600
    negocio    = 10485760
  }
  validation {
    condition     = alltrue([for v in values(var.teto_bytes_workgroup) : v >= 10485760])
    error_message = "O Athena não aceita teto abaixo de 10 MiB."
  }
}

variable "colunas_ocultas_analista" {
  type    = list(string)
  default = ["cliente_id"]
  validation {
    condition     = contains(var.colunas_ocultas_analista, "cliente_id")
    error_message = "cliente_id é identificador de pessoa e precisa ficar oculto para a analista."
  }
}

variable "glue_workers" {
  type    = number
  default = 2
}

variable "glue_timeout_minutos" {
  type    = number
  default = 15
}
