# The knowledge base: AWS parses, chunks, embeds and indexes the guides, and searches them.
#
# Type MANAGED means there is no vector database, embedding model or reranker to set up here.

resource "aws_bedrockagent_knowledge_base" "guides" {
  name        = "${var.project}-guides"
  description = "IRAS e-Tax Guides on GST"
  role_arn    = aws_iam_role.knowledge_base.arn

  knowledge_base_configuration {
    type = "MANAGED"

    managed_knowledge_base_configuration {
      embedding_model_type = "MANAGED"
    }
  }

  # The role must be able to read the bucket before the knowledge base uses it.
  depends_on = [aws_iam_role_policy.knowledge_base]
}

resource "aws_bedrockagent_data_source" "guides" {
  name              = "${var.project}-s3"
  knowledge_base_id = aws_bedrockagent_knowledge_base.guides.id

  data_source_configuration {
    type = "MANAGED_KNOWLEDGE_BASE_CONNECTOR"

    managed_knowledge_base_connector_configuration {
      connector_parameters = jsonencode({
        type    = "S3"
        version = "1"
        connectionConfiguration = {
          bucketName           = aws_s3_bucket.guides.id
          bucketOwnerAccountId = local.account_id
        }
        # AWS's defaults. They must be written out: AWS adds them to its reply, and the
        # provider stops with "inconsistent result" if they are missing here.
        aclEnabled          = false
        filterConfiguration = { maxFileSizeInMegaBytes = "500" }
      })

      media_extraction_configuration {
        image_extraction_configuration {
          image_extraction_status = "ENABLED"
        }
      }
    }
  }

  # No chunking block: the default is 300 tokens with 20% overlap. Chunking can't be changed
  # later; a different strategy needs a new data source.
  vector_ingestion_configuration {
    parsing_configuration {
      parsing_strategy = "SMART_PARSING" # picks a parser per document, including for tables
    }
  }
}

# --- The role the knowledge base uses: read this bucket, publish its own metrics ---------

data "aws_iam_policy_document" "knowledge_base_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["bedrock.amazonaws.com"]
    }

    # Only knowledge bases in this account may use the role ("confused deputy" protection).
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:bedrock:${var.region}:${local.account_id}:knowledge-base/*"]
    }
  }
}

data "aws_iam_policy_document" "knowledge_base" {
  statement {
    sid       = "ListGuides"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.guides.arn]
  }
  statement {
    sid       = "ReadGuides"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.guides.arn}/*"]
  }
  statement {
    sid       = "PublishMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"] # this action can't be limited to a resource, only to a namespace

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["AWS/Bedrock/KnowledgeBases"]
    }
  }
}

resource "aws_iam_role" "knowledge_base" {
  name               = "${var.project}-knowledge-base"
  description        = "Lets the Bedrock knowledge base read the guides"
  assume_role_policy = data.aws_iam_policy_document.knowledge_base_trust.json
}

resource "aws_iam_role_policy" "knowledge_base" {
  name   = "read-guides"
  role   = aws_iam_role.knowledge_base.id
  policy = data.aws_iam_policy_document.knowledge_base.json
}
