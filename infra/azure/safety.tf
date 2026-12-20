# Checks on everything sent to and from the answer model. Prompt Shields are the "Jailbreak" and
# "Indirect Attack" filters: they block attempts to override the instructions, in the question or
# hidden in a document.
#
# List every filter we want. Read back from Azure, the policy shows only these filters, and none
# from the base policy.

locals {
  harm_filters = [
    for pair in setproduct(["Hate", "Sexual", "Violence", "Selfharm"], ["Prompt", "Completion"]) :
    { name = pair[0], source = pair[1], threshold = "Medium" } # Medium = Azure's default
  ]
  attack_filters = [
    { name = "Jailbreak", source = "Prompt", threshold = null },
    { name = "Indirect Attack", source = "Prompt", threshold = null },
  ]
}

resource "azurerm_cognitive_account_rai_policy" "rag" {
  name                 = "${var.project}-safety"
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  base_policy_name     = "Microsoft.DefaultV2"
  mode                 = "Blocking" # check first, then answer

  dynamic "content_filter" {
    for_each = concat(local.harm_filters, local.attack_filters)

    content {
      name               = content_filter.value.name
      source             = content_filter.value.source
      severity_threshold = content_filter.value.threshold
      filter_enabled     = true
      block_enabled      = true
    }
  }
}
