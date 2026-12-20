# Finished answers, so the same question doesn't cost money twice. Cosmos DB serverless: pay per
# request, nothing while idle.

resource "azurerm_cosmosdb_account" "cache" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  offer_type                   = "Standard"
  local_authentication_enabled = false # sign-in with Entra ID only
  minimal_tls_version          = "Tls12"

  capabilities {
    name = "EnableServerless"
  }

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.rag.location
    failover_priority = 0
  }
}

resource "azurerm_cosmosdb_sql_database" "cache" {
  name                = "cache"
  resource_group_name = azurerm_resource_group.rag.name
  account_name        = azurerm_cosmosdb_account.cache.name
}

resource "azurerm_cosmosdb_sql_container" "answers" {
  name                = "answers"
  resource_group_name = azurerm_resource_group.rag.name
  account_name        = azurerm_cosmosdb_account.cache.name
  database_name       = azurerm_cosmosdb_sql_database.cache.name
  partition_key_paths = ["/id"]
  default_ttl         = var.cache_seconds # Cosmos DB deletes older answers by itself
}

# Cosmos DB has its own roles for data. This is its built-in "Data Contributor", for this
# container only.
resource "azurerm_cosmosdb_sql_role_assignment" "pipeline" {
  resource_group_name = azurerm_resource_group.rag.name
  account_name        = azurerm_cosmosdb_account.cache.name
  principal_id        = azurerm_user_assigned_identity.pipeline.principal_id
  role_definition_id  = "${azurerm_cosmosdb_account.cache.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  scope               = "${azurerm_cosmosdb_account.cache.id}/dbs/${azurerm_cosmosdb_sql_database.cache.name}/colls/${azurerm_cosmosdb_sql_container.answers.name}"
}
