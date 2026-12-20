# The role that answers questions. The Lambda function (Phase 2) runs as this role.
# From your own machine the pipeline runs with your AWS CLI login instead.

data "aws_iam_policy_document" "pipeline_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "pipeline" {
  statement {
    sid       = "SearchGuides"
    actions   = ["bedrock:Retrieve", "bedrock:GetDocumentContent"]
    resources = [aws_bedrockagent_knowledge_base.guides.arn]
  }
  statement {
    sid = "AgenticRetrieval"
    # AWS doesn't allow limiting these two to one knowledge base. The model is picked by AWS,
    # so its name isn't known in advance either.
    actions   = ["bedrock:AgenticRetrieveStream", "bedrock:InvokeModelWithResponseStream"]
    resources = ["*"]
  }
  statement {
    sid     = "ApplyGuardrail"
    actions = ["bedrock:ApplyGuardrail"]
    resources = [
      aws_bedrock_guardrail.rag.guardrail_arn,
      "arn:aws:bedrock:*:${local.account_id}:guardrail-profile/apac.guardrail.v1:0",
    ]
  }
  statement {
    sid       = "AnswerCache"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [aws_dynamodb_table.answers.arn]
  }
  statement {
    sid       = "WriteLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.ask.arn}:*"]
  }
  statement {
    sid       = "PublishMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["AWS/Bedrock/KnowledgeBases"]
    }
  }
}

resource "aws_iam_role" "pipeline" {
  name               = "${var.project}-pipeline"
  description        = "Answers questions from the knowledge base"
  assume_role_policy = data.aws_iam_policy_document.pipeline_trust.json
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "answer-questions"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}
