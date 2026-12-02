output "state_bucket" {
  description = "Bucket S3 do Terraform state"
  value       = aws_s3_bucket.state.bucket
}

output "lock_table" {
  description = "Tabela DynamoDB de locking do state"
  value       = aws_dynamodb_table.locks.name
}

output "region" {
  value = var.region
}
