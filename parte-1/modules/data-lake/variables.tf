variable "grupo" {
  description = "Identificador do grupo"
  type        = string
}

variable "turma" {
  description = "Código da turma"
  type        = string
}

variable "region" {
  description = "Região AWS"
  type        = string
}

variable "data_referencia" {
  description = "Último dia da janela de 30 dias da pergunta de negócio (fixo, sem CURRENT_DATE)"
  type        = string
  default     = "2026-11-30"
}

variable "data_inicio" {
  description = "Primeiro dia da janela de 30 dias da pergunta de negócio"
  type        = string
  default     = "2026-11-01"
}
