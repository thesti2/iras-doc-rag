# Azure AI Search: holds the index, searches it, reranks, and runs the agentic retrieval.
# Costs about $2.40 a day, also when idle. Run `terraform destroy` when you are done.
#
# The index, indexer and knowledge base inside it are created by `iras-doc-rag ingest` (Phase 2):
# Terraform's Azure provider has no resources for them.

resource "azurerm_search_service" "rag" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  # Basic, not free: with the free tier the model could only be reached with a stored key.
  sku             = "basic"
  replica_count   = 1
  partition_count = 1

  # Reranking. "free" = 1,000 requests a month, then errors instead of a bill.
  semantic_search_sku = "free"

  local_authentication_enabled = false # no API keys, sign-in with Entra ID only

  # The service's own login, used to read the guides and call the models (see access.tf).
  identity {
    type = "SystemAssigned"
  }
}
