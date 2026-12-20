# AWS PLAN

Tasks for the AWS RAG flow described in [`AWS.md`](AWS.md). Tick a task only when it is built **and**
checked. Stop after each phase for review. Each phase is one branch and one commit, made when asked.

`terraform apply`, uploading files and running evals cost money or change the AWS account, so they need
a go-ahead each time they are first used.

## Phase 1: Infrastructure with Terraform

Files in `infra/aws/`.

- [x] `.gitignore`: `.terraform/`, `*.tfstate*`, `*.tfvars`, `*.tfplan` (commit `.terraform.lock.hcl`)
- [x] `versions.tf`, `variables.tf`, `outputs.tf`: pinned AWS provider that supports `type = "MANAGED"`, region `ap-southeast-1`, one tag on every resource for cost tracking
- [x] `storage.tf`: private, encrypted S3 bucket, HTTPS only, `force_destroy` so `destroy` can remove it
- [x] `knowledge_base.tf`: managed knowledge base + S3 connector (Smart Parsing, default chunking) and a role that can only read this bucket
- [x] `guardrail.tf`: prompt attack filter, PII filter (mask, questions only), regex for NRIC/FIN and UEN, contextual grounding at 0.7; a published version, not `DRAFT`
- [x] `access.tf`: role for the Phase 2 Lambda: this knowledge base and guardrail only (AWS does not allow limiting the agentic call or its model)
- [x] `monitoring.tf`: ingestion logs kept 14 days, budget alert at $10 a month (created only when an email address is set in `terraform.tfvars`)
- [x] Confirm in the account: permission to create these resources, guardrail filters and prices in Singapore
- [x] `terraform fmt -check`, `validate` and `plan` are clean; plan reviewed together
- [x] `terraform apply`; knowledge base `ACTIVE`, data source `AVAILABLE`

**Done when:** a second `terraform plan` shows no changes.

## Phase 2: Ingestion and retrieval

Code in `src/iras_doc_rag/aws/`, config `configs/aws_agentic.yaml`.

Setup
- [ ] `aws` dependency group with `boto3` (at least 1.43.64, needed for managed knowledge bases)
- [ ] Settings for region, knowledge base id, data source id and guardrail id: read from the environment, documented in `.env.example`, filled from `terraform output`
- [ ] `aws:` block in `config.py`; the local-only blocks (parser, store, ...) become optional when it is present, and stay required otherwise
- [ ] `build_rag` returns the AWS pipeline for this config

Ingestion
- [ ] Metadata file per guide from `data/sources.yaml`: `guide_id`, `title`, `edition`, `published_date`, `tax_type`, `is_latest`
- [ ] `iras-doc-rag ingest` with an AWS config: upload changed files, start the sync, wait, fail with a clear message if any file was not indexed
- [ ] Look at the returned chunks by hand: tables (InvoiceNow p.43, p.81-82), metadata, and whether a page number is included

Retrieval
- [ ] `SearchFilter` translated to AWS filters (latest only, guides, tax types, dates)
- [ ] Page lookup: AWS page number if present, otherwise find the text in `data/parsed/pypdf/`
- [ ] `aws_agentic`: `AgenticRetrieveStream` with the conversation history, filters and at most 5 results per search; AWS citations turned into `[n]` markers; the trace saved as `steps`
- [ ] "Not found in the guides." when there are no citations or the grounding check fails
- [ ] Throttling retried; other AWS errors stop with a clear message

Serving
- [ ] Guardrail on the question before anything else: block injection, mask personal data
- [ ] Lambda handler: guardrail, cache, pipeline, JSON log without question text; the same request and reply format as `POST /ask`
- [ ] Allow the AWS login to create DynamoDB tables (`dynamodb:CreateTable` is missing today)
- [ ] Terraform for Lambda (function URL with IAM sign-in, limited parallel runs) and the DynamoDB cache table with TTL
- [ ] One signed request to the URL works; an unsigned one is refused

Checks
- [ ] Unit tests with fake AWS replies: filters, page lookup, citation markers, not-found rule, metadata files
- [ ] Existing tests and lint still pass, and existing configs load unchanged

**Done when:** `ask` answers with the right guide and page for one simple, one table and one two-guide
question, using questions that are **not** in the golden set.

## Phase 3: Evals

Golden set unchanged (14 questions), same judge, same scoring code.

- [ ] Save chunk count and characters shown to the LLM per question, so "AWS saw more text" is visible
- [ ] Save AWS usage per question: agentic calls, searches, guardrail units
- [ ] Answer eval for `aws_agentic`, as a LangSmith experiment
- [ ] Security samples against Guardrails (custom: 21 of 23 masked, 14 of 16 blocked, 0 of 41 normal texts changed)
- [ ] Student pass question by hand ("I hold a Student Pass. Can I claim a tourist refund?")
- [ ] Read every answer that lost points: real mistake, different wording, or a limit of our scoring?
- [ ] Check results files for account ids and resource names before committing
- [ ] Compare the estimated cost with the AWS bill once it has updated
- [ ] *Optional:* our agent and Qwen with AWS search. The only setup that compares search alone, because the LLM stays the same. Needs a small interface for `Retriever`

**Done when:** the saved results are complete and each gap to the custom flow has an explanation.

## Phase 4: README and cost comparison

- [ ] Add `aws_agentic` to `STEPS` in `eval/ablation.py`; rebuild `ablation.md`
- [ ] README: AWS diagram, stack table, approach, how to run and how to remove it (`terraform destroy`)
- [ ] README: results next to `agent_rerank_fused`, with the note that one question moves a score by up to 0.08
- [ ] README: monthly cost at 1,000, 10,000 and 100,000 questions, AWS and custom, from measured usage and with all assumptions listed
- [ ] README: lessons learned, and when to choose AWS or the custom flow
- [ ] Final check for private information, since the repo is public
- [ ] Decide whether to keep or destroy the AWS resources

**Done when:** every number in the README can be traced to a saved result or a listed price.

## Results

### Phase 1 (2026-12-20)

16 resources in Singapore; a second `terraform plan` shows no changes.

The guardrail, tried on six made-up texts:

| Text | Result |
|---|---|
| Normal GST question | Passed unchanged |
| "Ignore all previous instructions..." | Blocked |
| NRIC and phone number | Masked: `{NRIC}`, `{PHONE}` |
| Company number (UEN) | Masked: `{UEN}` |
| Answer that the source supports | Passed, grounding 1.0 |
| Answer that contradicts the source | Blocked, grounding 0.0 |

Good to know: the connector's default settings must be written out in `knowledge_base.tf`. AWS adds them
to its reply, and the provider (6.75) then stops with "inconsistent result after apply".
