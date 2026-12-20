# The guardrail, called on its own (ApplyGuardrail) at two points:
#
#   the question  block prompt injection, mask personal data
#   the answer    check that the guides support it
#
# It is not attached to the agentic retrieval call itself: there, AWS supports only blocking,
# so a question with a phone number in it would be refused instead of masked.

resource "aws_bedrock_guardrail" "rag" {
  name                      = "${var.project}-guardrail"
  description               = "Injection and personal data in questions, grounding of answers"
  blocked_input_messaging   = "This question can't be processed. Please ask about the IRAS guides."
  blocked_outputs_messaging = "Not found in the guides."

  # The Standard tier detects more kinds of prompt attack, and needs a cross-region profile:
  # text may be checked in other Asia Pacific regions.
  cross_region_config {
    guardrail_profile_identifier = "arn:aws:bedrock:${var.region}:${local.account_id}:guardrail-profile/apac.guardrail.v1:0"
  }

  content_policy_config {
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE" # AWS requires NONE: attacks come from the user, not the model
    }
    tier_config {
      tier_name = "STANDARD"
    }
  }

  # Masked in questions only. Answers quote public guides, where masking would do damage.
  sensitive_information_policy_config {
    dynamic "pii_entities_config" {
      for_each = ["EMAIL", "PHONE", "CREDIT_DEBIT_CARD_NUMBER", "NAME", "ADDRESS"]

      content {
        type           = pii_entities_config.value
        action         = "ANONYMIZE"
        input_action   = "ANONYMIZE"
        input_enabled  = true
        output_action  = "NONE"
        output_enabled = false
      }
    }

    # Singapore identifiers that AWS has no built-in type for. Same shapes as api/pii.py.
    dynamic "regexes_config" {
      for_each = {
        NRIC     = "\\b[STFGMstfgm]\\d{7}[A-Za-z]\\b"
        PASSPORT = "\\b[EKek]\\d{7}[A-Za-z]\\b"
        UEN      = "\\b(\\d{8,9}[A-Z]|[TSR]\\d{2}[A-Z]{2}\\d{4}[A-Z]|M[A-Z0-9]-?\\d{7}-?[A-Z0-9])\\b"
      }

      content {
        name           = regexes_config.key
        description    = "Singapore ${regexes_config.key}"
        pattern        = regexes_config.value
        action         = "ANONYMIZE"
        input_action   = "ANONYMIZE"
        input_enabled  = true
        output_action  = "NONE"
        output_enabled = false
      }
    }
  }

  contextual_grounding_policy_config {
    filters_config {
      type      = "GROUNDING" # is the answer supported by the guide text?
      threshold = var.grounding_threshold
    }
    filters_config {
      type      = "RELEVANCE" # does it answer the question?
      threshold = var.grounding_threshold
    }
  }
}

# A fixed version for the pipeline to use; the working draft can change at any time.
resource "aws_bedrock_guardrail_version" "rag" {
  guardrail_arn = aws_bedrock_guardrail.rag.guardrail_arn
  description   = "Used by the pipeline"

  # A version is a snapshot, so publish a new one whenever the guardrail changes.
  lifecycle {
    replace_triggered_by = [aws_bedrock_guardrail.rag]
  }
}
