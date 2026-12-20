# Values the Python code needs. Copy them to .env (see .env.example). They are not secrets,
# but they identify this subscription's resources, so they stay out of the public repo.

output "storage_url" {
  value = azurerm_storage_account.guides.primary_blob_endpoint
}

output "storage_account_id" {
  value = azurerm_storage_account.guides.id # the indexer connects with this instead of a key
}

output "search_endpoint" {
  value = "https://${azurerm_search_service.rag.name}.search.windows.net"
}

output "foundry_endpoint" {
  value = azurerm_cognitive_account.foundry.endpoint
}

output "chat_deployment" {
  value = azurerm_cognitive_deployment.chat.name
}

output "embedding_deployment" {
  value = azurerm_cognitive_deployment.embedding.name
}

output "applicationinsights_connection_string" {
  value     = azurerm_application_insights.rag.connection_string
  sensitive = true
}
