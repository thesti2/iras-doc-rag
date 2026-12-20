# Microsoft Foundry: one resource for the models, Content Understanding (reads the PDFs) and
# Language (finds personal data).

resource "azurerm_cognitive_account" "foundry" {
  name                = local.unique_name
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  kind     = "AIServices"
  sku_name = "S0" # pay per use

  custom_subdomain_name = local.unique_name # needed to sign in with Entra ID
  local_auth_enabled    = false             # no API keys
}

# Plans the searches and writes the answers.
resource "azurerm_cognitive_deployment" "chat" {
  name                 = "chat"
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  rai_policy_name      = azurerm_cognitive_account_rai_policy.rag.name

  model {
    format  = "OpenAI"
    name    = "gpt-5.6-luna"
    version = "2026-07-09"
  }

  # "Global": Azure may process a request in another region. Fine here, the guides are public.
  sku {
    name     = "GlobalStandard"
    capacity = var.chat_tokens_per_minute
  }

  # A new version would change the eval results without us noticing.
  version_upgrade_option = "NoAutoUpgrade"
}

# The same embedding model as the custom pipeline.
resource "azurerm_cognitive_deployment" "embedding" {
  name                 = "text-embedding-3-small"
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = "text-embedding-3-small"
    version = "1"
  }

  sku {
    name     = "GlobalStandard"
    capacity = var.embedding_tokens_per_minute
  }

  version_upgrade_option = "NoAutoUpgrade"

  # Azure refuses two changes to the same Foundry resource at the same time.
  depends_on = [azurerm_cognitive_deployment.chat]
}
