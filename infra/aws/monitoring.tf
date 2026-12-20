# Ingestion logs (one line per document, with the reason if it failed) and a budget warning.

resource "aws_cloudwatch_log_group" "ingestion" {
  # AWS expects this prefix for logs that its services deliver.
  name              = "/aws/vendedlogs/bedrock/${var.project}-ingestion"
  retention_in_days = var.log_retention_days
}

# Three parts: where the logs come from, where they go, and the link between the two.
resource "aws_cloudwatch_log_delivery_source" "ingestion" {
  name         = "${var.project}-ingestion"
  log_type     = "APPLICATION_LOGS"
  resource_arn = aws_bedrockagent_knowledge_base.guides.arn
}

resource "aws_cloudwatch_log_delivery_destination" "ingestion" {
  name = "${var.project}-ingestion"

  delivery_destination_configuration {
    destination_resource_arn = aws_cloudwatch_log_group.ingestion.arn
  }
}

resource "aws_cloudwatch_log_delivery" "ingestion" {
  delivery_source_name     = aws_cloudwatch_log_delivery_source.ingestion.name
  delivery_destination_arn = aws_cloudwatch_log_delivery_destination.ingestion.arn
}

# Warns at 80% and 100% of the budget. Counts all Bedrock use in this account, not only this
# project: a budget per tag first needs the tag to be activated in the billing console.
resource "aws_budgets_budget" "bedrock" {
  count = var.budget_email == "" ? 0 : 1

  name         = "${var.project}-bedrock"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "Service"
    values = ["Amazon Bedrock"]
  }

  dynamic "notification" {
    for_each = [80, 100]

    content {
      notification_type          = "ACTUAL"
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.budget_email]
    }
  }
}
