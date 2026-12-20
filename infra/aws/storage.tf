# S3 bucket for the guides (PDFs) and their metadata files. `iras-doc-rag ingest` fills it.

resource "aws_s3_bucket" "guides" {
  # A prefix, not a fixed name: bucket names are unique across all AWS customers.
  bucket_prefix = "${var.project}-guides-"

  # Lets `terraform destroy` remove a bucket that still has files. The guides can always be
  # downloaded again.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "guides" {
  bucket = aws_s3_bucket.guides.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# S3 encrypts every file by default (SSE-S3). The guides are public documents, so a
# customer-managed key would add cost without protecting anything.

data "aws_iam_policy_document" "https_only" {
  statement {
    sid       = "DenyPlainHttp"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.guides.arn, "${aws_s3_bucket.guides.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "https_only" {
  bucket = aws_s3_bucket.guides.id
  policy = data.aws_iam_policy_document.https_only.json

  depends_on = [aws_s3_bucket_public_access_block.guides]
}
