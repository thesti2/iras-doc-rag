# Logs, traces and a budget warning.

resource "azurerm_log_analytics_workspace" "rag" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  sku               = "PerGB2018" # pay per use
  retention_in_days = var.log_retention_days
  daily_quota_gb    = var.daily_log_limit_gb
}

# One trace per question, sent by our code (src/iras_doc_rag/azure/tracing.py).
resource "azurerm_application_insights" "rag" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  application_type             = "web"
  workspace_id                 = azurerm_log_analytics_workspace.rag.id
  retention_in_days            = var.log_retention_days
  local_authentication_enabled = false # only signed-in senders
}

# The search service's response times and number of searches. Not its request log
# ("OperationLogs"): that one stores the text of every search, which comes from the question.
resource "azurerm_monitor_diagnostic_setting" "search" {
  name                       = "search-logs" # a new name would delete and recreate it
  target_resource_id         = azurerm_search_service.rag.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.rag.id

  enabled_metric {
    category = "AllMetrics"
  }
}

# Warns at 80% and 100% of the budget, for this project's resource group only. Azure sends it to
# the subscription's owners, so no email address is needed here. It can arrive a day late.
resource "azurerm_consumption_budget_resource_group" "rag" {
  name              = var.project
  resource_group_id = azurerm_resource_group.rag.id
  amount            = var.monthly_budget
  time_grain        = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }

  dynamic "notification" {
    for_each = [80, 100]

    content {
      threshold     = notification.value
      operator      = "GreaterThan"
      contact_roles = ["Owner"]
    }
  }

  lifecycle {
    ignore_changes = [time_period] # otherwise it would be created again every month
  }
}
