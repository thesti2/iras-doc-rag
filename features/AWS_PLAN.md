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
- [x] `aws` dependency group with `boto3` (at least 1.43.64, needed for managed knowledge bases)
- [x] Settings for region, knowledge base id, data source id and guardrail id: read from the environment, documented in `.env.example`, filled from `terraform output`
- [x] `aws:` block in `config.py`; the local-only blocks (parser, store, ...) become optional when it is present, and stay required otherwise
- [x] `build_rag` returns the AWS pipeline for this config

Ingestion
- [x] Metadata file per guide from `data/sources.yaml`: `guide_id`, `title`, `edition`, `published_date`, `tax_type`, `is_latest`
- [x] `iras-doc-rag ingest` with an AWS config: upload changed files, start the sync, wait, fail with a clear message if AWS reports any problem (it can say `COMPLETE` and still index nothing)
- [x] Look at the returned chunks by hand: tables (InvoiceNow p.42-43, p.81) are intact, metadata is there, and every passage has a page number

Retrieval
- [x] `SearchFilter` translated to AWS filters (latest only, guides, tax types, dates)
- [x] Page number: taken from AWS (`_excerpt_page_number`). Compared with the PDF text: 44 of 51 clear matches exact, the other 7 one page off, so no lookup of our own
- [x] `aws_agentic`: `AgenticRetrieveStream` with the conversation history, filters, at most 5 results per search and the same "not found" rule our own model gets; AWS citations turned into `[n]` markers; the trace saved as `steps`
- [x] "Not found in the guides." when there are no citations or no cited part passes the grounding check; `grounded` is true only if every part passes
- [x] Throttling retried; other AWS errors stop with a clear message

Serving
- [x] Guardrail on the question before anything else: block injection, mask personal data
- [x] Lambda handler: guardrail, cache, pipeline, JSON log without question text; the same request and reply format as `POST /ask`
- [x] Create the DynamoDB table (the IAM simulator reported a deny from the AWS Organization, but creating it worked)
- [x] Terraform for Lambda (function URL with IAM sign-in, limited parallel runs) and the DynamoDB cache table with TTL
- [x] One signed request to the URL works; an unsigned one is refused

Checks
- [x] Unit tests with fake AWS replies: filters, pages, citation markers, not-found rule, metadata files, cache, Lambda requests
- [x] Existing tests and lint still pass, and existing configs load unchanged

**Done when:** `ask` answers with the right guide and page for one simple, one table and one two-guide
question, using questions that are **not** in the golden set.

## Phase 3: Evals

Golden set unchanged (14 questions), same judge, same scoring code.

- [x] Save chunk count and characters shown to the LLM per question (AWS turned out to see less text, not more)
- [x] Save AWS usage per question: agentic calls, searches, guardrail units
- [x] Answer eval for `aws_agentic`, as a LangSmith experiment
- [x] Security samples against Guardrails (custom: 21 of 23 masked, 14 of 16 blocked, 0 of 41 normal texts changed)
- [x] Student pass question by hand ("I hold a Student Pass. Can I claim a tourist refund?")
- [x] Read every answer that lost points: real mistake, different wording, or a limit of our scoring?
- [x] Check results files for account ids and resource names before committing
- [ ] Compare the estimated cost with the AWS bill once it has updated
- [ ] *Optional:* our agent and Qwen with AWS search. The only setup that compares search alone, because the LLM stays the same. Needs a small interface for `Retriever`

**Done when:** the saved results are complete and each gap to the custom flow has an explanation.

## Phase 4: README and cost comparison

- [x] Add `aws_agentic` to `STEPS` in `eval/ablation.py`; rebuild `ablation.md`
- [x] README: AWS diagram, stack table, approach, how to run and how to remove it (`terraform destroy`)
- [x] README: results next to `agent_rerank_fused`, with the note that one question moves a score by up to 0.08
- [x] README: monthly cost at 1,000, 10,000 and 100,000 questions, AWS and custom, from measured usage and with all assumptions listed
- [x] README: lessons learned, and when to choose AWS or the custom flow
- [x] Final check for private information, since the repo is public
- [x] Decide whether to keep or destroy the AWS resources: destroyed on 2026-12-20 (all 20, nothing left in the account). The saved results stay; `terraform apply` and `ingest` bring the flow back, with new ids for `.env`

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

### Phase 2 (2026-12-20)

Indexing the 4 guides took 343 seconds. Live checks used questions that are not in the golden set.

- **Managed knowledge bases accept text, numbers and text lists only.** One true/false value made AWS
  reject all four guides, while the job still ended as `COMPLETE` with 0 failures. The reason is only in
  `failureReasons`, so `ingest` now treats any reason as an error. `is_latest` is stored as "yes"/"no".
- **AWS answers from general knowledge unless told not to.** It gave a corporate tax rate and filing dates
  that are not in the guides. With our own "not found" rule added to the question: 4 of 5 out-of-scope
  questions refused word for word, the fifth without citations (so also "not found"), and 5 of 5 normal
  questions still answered.
- **One grounding score for a whole answer is too strict.** It rejected 5 of 8 good answers, because one
  weak part (often a table) fails all of it. Per part, at the same 0.7 threshold: 30 of 34 genuine parts
  accepted, 0 of 10 parts with changed figures accepted. Small sample; Phase 3 gives the real numbers.
- **Trade-off:** an answer with at least one supported part is shown, with `grounded: false` if any other
  part could not be confirmed. Our own agent replies "not found" instead.

The deployed `POST /ask`, checked with made-up personal data:

| Request | Result |
|---|---|
| Not signed | 403, refused by AWS before our code runs |
| Signed question | 200, right guide and page |
| Same question again | 200, from the cache |
| NRIC and phone number in the question | Masked and answered |
| "Ignore all previous instructions..." | 400, blocked |
| Outside the guides | "Not found in the guides." |
| Misspelt field | 422 |

No question text or personal data in the cache table or the logs. A second `terraform plan` shows no
changes.

### Phase 3 (2026-12-20)

Golden set of 14 questions, one run each. One question moves a score by up to 0.08, so only large gaps
mean something.

| | `agent_rerank_fused` (ours) | `aws_agentic` |
|---|---|---|
| Source recall | **0.96** | 0.88 |
| Citation precision / recall | 0.75 / 0.96 | **0.85** / 0.96 |
| Context precision / recall | **0.72** / **1.00** | 0.64 / 0.97 |
| Faithfulness | 0.95 | 0.96 |
| Answer relevancy | 0.79 | 0.82 |
| Out-of-scope questions refused | 2 of 2 | 2 of 2 |
| Seconds per question | 13.7 (local GPU) | **4.2** |
| Guide text shown per question | 5.8 passages, 9,268 characters | 5.7 passages, 6,484 characters |
| Personal data masked | 21 of 23 | 21 of 23 |
| Attacks blocked | **14 of 16** | 13 of 16 |
| Normal texts changed | 0 of 41 | 0 of 41 |

Why the scores differ:

- **Two-guide questions (q09, q10) cause the whole gap in source recall.** AWS searched once for each and
  worked from 5 passages. Our agent splits such a question, searches for each part and ended with 8.
  - q09: the date is right, but the "end of the calendar year" condition is missing from the answer.
  - q10: the answer (code SR, 9%) is right, but no passage AWS used says so. The table on page 81 was
    split, and the cited passage holds only the NA and SRRC rows. The grounding check still passed it, so
    a pass does not prove that the citation is right.
- **Citation precision is higher for AWS** mostly because of q03, q07 and q08, where our agent also cites
  passages next to the right one.
- **One of 12 answers (q04) was shown although only 2 of its 3 parts were confirmed.** The answer is right.
  Our own agent would have replied "not found" in such a case.
- **The two miss different things.** AWS masks names and street addresses, which our patterns can't. It
  missed a passport number made of digits only, and a phone number next to other personal data (the same
  number was masked in another sentence). It let through `[INST]` markup, a fake "system:" line and a
  paraphrase, but blocked the attack in Malay.
- **Student Pass question:** answered correctly by AWS, with the right page.

Cost, estimated from the recorded usage (14 calls, 17 searches, 67 grounding units): $0.08 for the run, or
about $0.006 per question. Not yet compared with the bill.

Also found: one security sample was cut off at its "#" (a comment in YAML), so two identifiers counted as
masked without being tested. Fixed; our own score is still 21 of 23.

### Phase 4 (2026-12-20)

How the monthly costs in the README were worked out, in USD per question:

| | Calculation | Result |
|---|---|---|
| AWS | 0.004 call + 17/14 searches x 0.001 + 67/14 grounding units x 0.0001 + 0.00025 question check + 0.00005 Lambda, DynamoDB and logs | 0.0060 |
| Own PC | 0.35 kW x 13.7 s / 3,600 x (S$0.3116 / 1.30) + 400 embedding tokens x $0.02 per million | 0.00033 |
| Rented server, per month | 730 hours x 0.736 + 100 GB x 0.096 | 547 |

AWS and the rented server cost the same at about 91,000 questions a month. 350 W, 400 tokens, 1.30 and the
Lambda time are assumptions. The searches, grounding units and 13.7 s come from the saved results.

### Tuning AWS after Phase 4 (2026-12-20)

Two request settings, tried on 20 new questions that are not in the golden set (each asked twice):

| Setting | Quotes found, easier set | Quotes found, harder set |
|---|---|---|
| Current: 5 results per search | 36 of 36 | 19 of 30 |
| 10 results per search | 34 of 36 | **24 of 30** |
| "Search each part separately" added to the question | 34 of 36 | 22 of 30 |

Then one run of the golden set with 10 results (`configs/aws_agentic_top10.yaml`):

| | 5 results | 10 results |
|---|---|---|
| Source recall | 0.88 | 0.88 |
| Citation P / R | **0.85** / 0.96 | 0.79 / 0.96 |
| Context precision / recall | 0.64 / 0.97 | **0.73** / 0.97 |
| Faithfulness | 0.96 | 0.96 |
| Answer relevancy | 0.82 | 0.77 |
| Seconds, estimated cost per question | 4.2 s, $0.006 | 4.1 s, $0.006 |

- **5 results stays the default.** 10 found more evidence on the harder questions, but the golden scores did
  not improve, and no difference there is larger than one question can cause.
- **q09 and q10 still lose the same points.** The missing table row for q10 is in the index, and a plain
  search for its wording finds it first. The agentic search does not return it.
- **Our source recall may be too low for AWS.** For q10 its answer repeats that row word for word, although
  neither the search results in the trace nor the final passages contain it. AWS says it can expand top
  passages to more of the document, so its model may see more than the API returns. Not proven.
- **A mistake no setting fixed:** for purchases from a supplier that is not GST-registered, AWS gives code
  NG. The guide says NR.

#### Retrieval instruction

AWS's own setting for steering the agent. The same 20 questions plus 4 more out-of-scope ones, each asked
twice, with the current settings measured again at the same time:

| | Current | Instruction + our rule | Instruction only |
|---|---|---|---|
| Quotes found, easier set | 36 of 36 | 36 of 36 | 36 of 36 |
| Quotes found, harder set | 20 of 30 | 21 of 30 | 18 of 30 |
| Out-of-scope questions refused | 12 of 12 | 12 of 12 | 10 of 12 |
| Searches per question | 1.7 | 1.8 | 1.8 |

- **Not adopted.** One quote more is within the normal variation (the current settings found 19 and 20 of 30
  in two tests). AWS still searched once for about half of the two-part questions, although the instruction
  asks for one search per part. The trace confirmed that the instruction was applied.
- **Our "not found" rule stays in the question.** With the instruction alone, AWS declined a question about
  Japan in its own words and cited our guides, so our code would not count it as a refusal.
- No golden-set run, because there was no gain to confirm.

The text that was tested:

- `retrievalGuidance`: "The documents are tax guides, each about one topic. If a question has more than one
  part, or touches more than one topic, run a separate search for each part, in the words the guides would
  use. For a code, rate, date or amount, search for the table or paragraph that states it. Before you stop,
  check that a retrieved passage states each fact the answer needs; if one is missing, search for it."
- `answerPolicy`: the same rule as in `aws/pipeline.py`.

#### A named model instead of the one AWS picks

**Blocked by the account, so not tested.** Nova Pro and Nova 2 Lite were both refused with "Too many tokens
per day" on the first call. The account's limits for the Nova and Claude models checked in Singapore are 0,
where AWS's defaults are in the millions. The managed setting is not affected.

To test it later:

- Ask AWS to raise the limits. Those per minute can be requested in Service Quotas; Nova's daily ones are
  marked as not adjustable there, so they probably need a support case.
- Claude models also need their marketplace agreement accepted in the account.
- `AgenticRetrieveStream` then takes `foundationModelType: CUSTOM` with the model's ARN. No re-indexing.

Not tried: other chunk sizes, our own Docling chunks, our own agent with AWS search.
