# Values the Python code needs. Copy them to .env (see .env.example). They are not secrets,
# but they identify this AWS account's resources, so they stay out of the public repo.

output "bucket" {
  value = aws_s3_bucket.guides.id
}

output "knowledge_base_id" {
  value = aws_bedrockagent_knowledge_base.guides.id
}

output "data_source_id" {
  value = aws_bedrockagent_data_source.guides.data_source_id
}

output "guardrail_id" {
  value = aws_bedrock_guardrail.rag.guardrail_id
}

output "guardrail_version" {
  value = aws_bedrock_guardrail_version.rag.version
}

output "ask_url" {
  value = aws_lambda_function_url.ask.function_url
}
