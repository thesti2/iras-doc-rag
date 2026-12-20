# Terraform and provider versions, and the AWS account and region to use.
#
# State is kept in a local file, which is enough for one person. It holds the AWS account id,
# so it is gitignored. Move it to an S3 backend before several people work on this.

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

# Credentials come from the AWS CLI login, never from these files.
provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project = var.project
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
}
