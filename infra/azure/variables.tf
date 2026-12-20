variable "region" {
  description = "Azure region. Agentic retrieval with medium effort is not offered in every region."
  type        = string
  default     = "southeastasia"
}

variable "project" {
  description = "Prefix for resource names, and the value of the Project tag."
  type        = string
  default     = "iras-doc-rag"
}

variable "chat_tokens_per_minute" {
  description = "Limit for the answer model, in thousands of tokens per minute. Shared with other deployments of this model in the subscription."
  type        = number
  default     = 100
}

variable "embedding_tokens_per_minute" {
  description = "Limit for the embedding model, in thousands of tokens per minute."
  type        = number
  default     = 120
}

variable "cache_seconds" {
  description = "How long a finished answer is kept and reused."
  type        = number
  default     = 3600
}

variable "log_retention_days" {
  description = "How long logs and traces are kept. 30 is the lowest Azure allows here."
  type        = number
  default     = 30
}

variable "daily_log_limit_gb" {
  description = "Azure stops collecting logs for the day above this size, so a mistake can't get expensive."
  type        = number
  default     = 0.1
}

variable "monthly_budget" {
  description = "Spend per month, in the subscription's billing currency, at which a warning is sent. It does not stop the spending."
  type        = number
  default     = 10
}
