# `POST /ask` on AWS. Build the package first: uv run python scripts/build_lambda.py

data "archive_file" "ask" {
  type        = "zip"
  source_dir  = "${path.module}/build/lambda"
  output_path = "${path.module}/build/lambda.zip"
}

resource "aws_cloudwatch_log_group" "ask" {
  name              = "/aws/lambda/${var.project}-ask"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "ask" {
  function_name    = "${var.project}-ask"
  description      = "Answers questions from the IRAS guides"
  role             = aws_iam_role.pipeline.arn
  filename         = data.archive_file.ask.output_path
  source_code_hash = data.archive_file.ask.output_base64sha256
  runtime          = "python3.14"
  handler          = "iras_doc_rag.aws.lambda_handler.handler"
  memory_size      = 512
  timeout          = 300 # seconds; an agentic answer can take more than a minute

  # At most two questions at once: each one costs money, so this also limits the bill.
  reserved_concurrent_executions = 2

  environment {
    variables = {
      PYTHONPATH            = "/var/task/src"
      AWS_KNOWLEDGE_BASE_ID = aws_bedrockagent_knowledge_base.guides.id
      AWS_GUARDRAIL_ID      = aws_bedrock_guardrail.rag.guardrail_id
      AWS_GUARDRAIL_VERSION = aws_bedrock_guardrail_version.rag.version
      CACHE_TABLE           = aws_dynamodb_table.answers.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.ask, aws_iam_role_policy.pipeline]
}

# A web address for the function. AWS_IAM: only requests signed by an AWS login of this account
# that may invoke the function get through; everyone else gets 403 before any code runs.
# (API Gateway would stop waiting after 30 seconds.)
resource "aws_lambda_function_url" "ask" {
  function_name      = aws_lambda_function.ask.function_name
  authorization_type = "AWS_IAM"
}
