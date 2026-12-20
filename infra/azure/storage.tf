# Blob Storage for the guides (PDFs). `iras-doc-rag ingest` fills it and sets each guide's
# metadata (title, edition, is_latest, ...) on the file itself.

resource "azurerm_storage_account" "guides" {
  # Storage names allow only lowercase letters and digits, at most 24.
  name                = substr(replace(local.unique_name, "-", ""), 0, 24)
  resource_group_name = azurerm_resource_group.rag.name
  location            = azurerm_resource_group.rag.location
  tags                = local.tags

  account_tier             = "Standard"
  account_replication_type = "LRS" # one data centre is enough: the guides can be downloaded again

  https_traffic_only_enabled      = true
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # sign-in with Entra ID only
}

resource "azurerm_storage_container" "guides" {
  name                  = "guides"
  storage_account_id    = azurerm_storage_account.guides.id
  container_access_type = "private"
}
