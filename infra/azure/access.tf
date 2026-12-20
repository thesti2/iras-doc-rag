# Who may do what. All sign-ins use Entra ID, so there are no keys to store.

# The login of the Azure Function that answers questions (function.tf).
resource "azurerm_user_assigned_identity" "pipeline" {
  name                = "${var.project}-pipeline"
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags
}

locals {
  foundry = azurerm_cognitive_account.foundry.id
  search  = azurerm_search_service.rag.id
  guides  = azurerm_storage_container.guides.id

  # The search service reads the guides, calls both models, and has Content Understanding read PDFs.
  search_service_roles = {
    read_guides = { role = "Storage Blob Data Reader", scope = local.guides }
    use_models  = { role = "Cognitive Services OpenAI User", scope = local.foundry }
    read_pdfs   = { role = "Cognitive Services User", scope = local.foundry }
  }

  # The function only asks questions: it can't change the index or the guides.
  pipeline_roles = {
    search        = { role = "Search Index Data Reader", scope = local.search }
    use_models    = { role = "Cognitive Services OpenAI User", scope = local.foundry } # grounding check
    personal_data = { role = "Cognitive Services User", scope = local.foundry }        # Language, Prompt Shields
    own_files     = { role = "Storage Blob Data Owner", scope = azurerm_storage_account.function.id }
    send_traces   = { role = "Monitoring Metrics Publisher", scope = azurerm_application_insights.rag.id }
  }

  # You, from your own machine: ingestion and evals. Being owner of the subscription is not
  # enough, because it doesn't include access to the data.
  developer_roles = {
    upload_guides = { role = "Storage Blob Data Contributor", scope = local.guides }
    create_index  = { role = "Search Service Contributor", scope = local.search }
    use_index     = { role = "Search Index Data Contributor", scope = local.search }
    use_models    = { role = "Cognitive Services OpenAI User", scope = local.foundry }
    personal_data = { role = "Cognitive Services User", scope = local.foundry }
  }
}

resource "azurerm_role_assignment" "search_service" {
  for_each = local.search_service_roles

  principal_id         = azurerm_search_service.rag.identity[0].principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = each.value.role
  scope                = each.value.scope
}

resource "azurerm_role_assignment" "pipeline" {
  for_each = local.pipeline_roles

  principal_id         = azurerm_user_assigned_identity.pipeline.principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = each.value.role
  scope                = each.value.scope
}

resource "azurerm_role_assignment" "developer" {
  for_each = local.developer_roles

  principal_id         = data.azurerm_client_config.current.object_id
  role_definition_name = each.value.role
  scope                = each.value.scope
}
