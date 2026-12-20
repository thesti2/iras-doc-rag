variable "region" {
  description = "AWS region. Managed knowledge bases are not offered in every region."
  type        = string
  default     = "ap-southeast-1"
}

variable "project" {
  description = "Prefix for resource names, and the value of the Project tag."
  type        = string
  default     = "iras-doc-rag"
}

variable "log_retention_days" {
  description = "How long CloudWatch keeps the logs."
  type        = number
  default     = 14
}

variable "grounding_threshold" {
  description = "Lowest score (0 to 0.99) at which an answer counts as supported by the guides and relevant to the question."
  type        = number
  default     = 0.7
}

variable "monthly_budget_usd" {
  description = "Bedrock spend per month at which a warning is sent. It does not stop the spending."
  type        = number
  default     = 10
}

variable "budget_email" {
  description = "Who gets the budget warning. Set it in terraform.tfvars (gitignored). Empty = no budget is created."
  type        = string
  default     = ""
}
