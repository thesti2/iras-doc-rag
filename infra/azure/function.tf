# `POST /ask` on Azure. After `apply`, upload the code:
#
#   uv run python scripts/deploy_azure_function.py

# Azure Functions keeps its own files here, and our code. Separate from the guides, so the
# function has no access to those.
resource "azurerm_storage_account" "function" {
  name                = "fn${random_string.suffix.result}${substr(replace(var.project, "-", ""), 0, 16)}"
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  account_tier             = "Standard"
  account_replication_type = "LRS"

  https_traffic_only_enabled      = true
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
}

resource "azurerm_storage_container" "code" {
  name                  = "code"
  storage_account_id    = azurerm_storage_account.function.id
  container_access_type = "private"
}

resource "azurerm_service_plan" "function" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  os_type  = "Linux"
  sku_name = "FC1" # Flex Consumption: pay per use, nothing while idle
}

resource "azurerm_function_app_flex_consumption" "ask" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags
  service_plan_id     = azurerm_service_plan.function.id

  runtime_name          = "python"
  runtime_version       = "3.14"
  instance_memory_in_mb = 512
  https_only            = true

  # At most two questions at once: each one costs money, so this also limits the bill.
  maximum_instance_count = 1
  http_concurrency       = 2

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.function.primary_blob_endpoint}${azurerm_storage_container.code.name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.pipeline.id

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.pipeline.id]
  }

  site_config {
    application_insights_connection_string = azurerm_application_insights.rag.connection_string
    minimum_tls_version                    = "1.2"
  }

  # No secrets: every service is reached with the function's own login.
  app_settings = {
    AZURE_CLIENT_ID        = azurerm_user_assigned_identity.pipeline.client_id
    AZURE_SEARCH_ENDPOINT  = "https://${azurerm_search_service.rag.name}.search.windows.net"
    AZURE_FOUNDRY_ENDPOINT = azurerm_cognitive_account.foundry.endpoint
    AZURE_CHAT_DEPLOYMENT  = azurerm_cognitive_deployment.chat.name
    AZURE_COSMOS_ENDPOINT  = azurerm_cosmosdb_account.cache.endpoint

    # Empty on purpose: otherwise the provider adds a storage key here, and keys are switched off.
    # The provider doesn't read the empty value back, so every `plan` shows this one line as a change.
    # Applying it again is harmless.
    AzureWebJobsStorage                       = ""
    AzureWebJobsStorage__accountName          = azurerm_storage_account.function.name
    AzureWebJobsStorage__credential           = "managedidentity"
    AzureWebJobsStorage__clientId             = azurerm_user_assigned_identity.pipeline.client_id
    APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "Authorization=AAD;ClientId=${azurerm_user_assigned_identity.pipeline.client_id}"
  }

  # Azure checks the sign-in before our code runs. Everyone else gets 401 or 403.
  auth_settings_v2 {
    auth_enabled           = true
    require_authentication = true
    unauthenticated_action = "Return401"

    active_directory_v2 {
      client_id            = azuread_application.ask.client_id
      tenant_auth_endpoint = "https://login.microsoftonline.com/${data.azurerm_client_config.current.tenant_id}/v2.0"
      allowed_applications = [local.azure_cli]
      allowed_identities   = [data.azurerm_client_config.current.object_id]
    }

    login {}
  }

  depends_on = [azurerm_role_assignment.pipeline]
}

# The sign-in needs a name for the function in the Entra ID directory. It has no password, and
# only the Azure CLI may ask for a token for it, for the person who ran Terraform:
#
#   az account get-access-token --resource "$(terraform output -raw function_sign_in)"

locals {
  azure_cli = "04b07795-8ddb-461a-bbee-02f9e1bf7b46" # the same id for everyone, published by Microsoft
}

resource "random_uuid" "ask_permission" {}

resource "azuread_application" "ask" {
  display_name     = "${var.project}-ask"
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azurerm_client_config.current.object_id]

  api {
    requested_access_token_version = 2

    oauth2_permission_scope {
      id                         = random_uuid.ask_permission.result
      value                      = "ask"
      type                       = "User"
      admin_consent_display_name = "Ask questions"
      admin_consent_description  = "Ask questions about the IRAS guides as the signed-in user."
      user_consent_display_name  = "Ask questions"
      user_consent_description   = "Ask questions about the IRAS guides as you."
    }
  }

  lifecycle {
    ignore_changes = [identifier_uris] # set by the next resource, because it contains the id
  }
}

resource "azuread_application_identifier_uri" "ask" {
  application_id = azuread_application.ask.id
  identifier_uri = "api://${azuread_application.ask.client_id}"
}

resource "azuread_application_pre_authorized" "azure_cli" {
  application_id       = azuread_application.ask.id
  authorized_client_id = local.azure_cli
  permission_ids       = [random_uuid.ask_permission.result]
}

resource "azuread_service_principal" "ask" {
  client_id = azuread_application.ask.client_id
  owners    = [data.azurerm_client_config.current.object_id]
}
