variable "region" {
  description = "Região AWS"
  type        = string
  default     = "us-east-1"
}

variable "sufixo_bucket" {
  description = "Vazio na conta da disciplina; em conta alternativa, um sufixo como -a1b2c3 se o nome global já existir."
  type        = string
  default     = ""
  validation {
    condition     = can(regex("^(-[a-z0-9]{1,12})?$", var.sufixo_bucket))
    error_message = "Use vazio ou um hífen seguido de 1 a 12 letras minúsculas/números."
  }
}
