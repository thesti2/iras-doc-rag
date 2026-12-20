# One resource group holds everything, so nothing else in the subscription is touched and
# `terraform destroy` can remove it all.

# The person running Terraform. They also run ingestion and the evals from their own machine.
data "azurerm_client_config" "current" {}

# Several names must be unique across all Azure customers.
resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

locals {
  unique_name = "${var.project}-${random_string.suffix.result}"
  tags        = { Project = var.project }
}

resource "azurerm_resource_group" "rag" {
  name     = var.project
  location = var.region
  tags     = local.tags
}
