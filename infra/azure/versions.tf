# Terraform and provider versions, and the Azure subscription to use.
#
# State is kept in a local file, which is enough for one person. It holds the subscription id and
# keys of some services, so it is gitignored. Move it to a Blob Storage backend before several
# people work on this.

terraform {
  required_version = ">= 1.10"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

# Sign-in and subscription come from the Azure CLI login (`az login`), never from these files.
provider "azurerm" {
  # Use that login for files in storage too, because storage keys are switched off.
  storage_use_azuread = true

  features {
    # Everything in the resource group belongs to this project, including what Azure adds by
    # itself (for example a default alert rule). Without this, `destroy` stops at such extras.
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
}
