# Answers already given, so a repeated question is not paid for twice. The key is a hash of the
# masked question, so no personal data is stored.

resource "aws_dynamodb_table" "answers" {
  name         = "${var.project}-answers"
  billing_mode = "PAY_PER_REQUEST" # no fixed cost
  hash_key     = "key"

  attribute {
    name = "key"
    type = "S"
  }

  # DynamoDB deletes entries after this time (it can take a day or two, so the code that
  # reads the cache checks the time as well).
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}
