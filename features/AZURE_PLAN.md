# AZURE PLAN

Tasks for the Azure RAG flow described in [`AZURE.md`](AZURE.md). Tick a task only when it is built **and**
checked. Stop after each phase for review. Each phase is one branch and one commit, made when asked.

`terraform apply`, uploading files and running evals cost money or change the Azure account, so they need
a go-ahead each time they are first used.

**The search service costs about $2.40 a day, also when idle.** Run `terraform destroy` at the end of each
working session unless we agree to keep it.

## Phase 1: Infrastructure with Terraform

Files in `infra/azure/`.

Checks before building (a blocked model stopped one AWS test, so this comes first)
- [x] The account may use the models in Singapore: limits for `gpt-5.6-luna` and `text-embedding-3-small` are above zero
- [x] The sign-in may create resources and assign roles
- [x] Agentic retrieval (`medium`), Content Understanding and Functions Flex Consumption are offered in Singapore
- [x] Personal data detection works in Singapore, through the Foundry resource

Build
- [x] `.gitignore` covers `infra/azure/` (state, variables, plans); commit `.terraform.lock.hcl`
- [x] `versions.tf`, `variables.tf`, `outputs.tf`: pinned `azurerm` provider, region `southeastasia`, one tag on every resource
- [x] `main.tf`: one resource group for this project only
- [x] `storage.tf`: private Blob container, HTTPS only, no account keys
- [x] `search.tf`: search service on Basic, 1 replica, 1 partition, managed identity, key sign-in off
- [x] `models.tf`: Foundry resource with `gpt-5.6-luna` and `text-embedding-3-small`; key sign-in off
- [x] `safety.tf`: a guardrail on the answer model with Prompt Shields set to block. Read back from Azure: it shows the filters we listed and none from the base policy
- [x] Language comes with the Foundry resource, no separate one needed
- [x] `access.tf`: least-privilege roles for the search service, the Function and the developer
- [x] `monitoring.tf`: Application Insights and a log workspace with a daily size limit, search service logs, logs kept for a short time, budget alert at 10 a month for this resource group, sent to the subscription's owners (so no email address in our files)
- [x] `terraform fmt -check`, `validate` and `plan` are clean; plan reviewed together
- [x] `terraform apply`; one test call to each model works

**Done when:** a second `terraform plan` shows no changes, and `destroy` followed by `apply` works.

Done on 2026-12-20. Destroying took 2 minutes and creating 11. Called directly, the answer model blocked
one jailbreak question and one attack hidden in a document. That is a smoke test, not a score: the
security samples run in Phase 3. All resources were destroyed again afterwards.

## Phase 2: Ingestion and retrieval

Code in `src/iras_doc_rag/azure/`, config `configs/azure_agentic.yaml`.

Setup
- [x] `azure` dependency group (`azure-search-documents` with stable API `2026-10-01`, `azure-identity`, `azure-storage-blob`)
- [x] Settings for endpoints and names: read from the environment, documented in `.env.example`, filled from `terraform output`
- [x] `azure:` block in `config.py`, next to `aws:`; only one of the two may be set, and existing configs load unchanged
- [x] `build_rag` returns the Azure pipeline for this config

Ingestion
- [x] Upload each guide with its metadata from `data/sources.yaml`: `guide_id`, `title`, `edition`, `published_date`, `tax_type`, `is_latest`
- [x] Create the index (text, vector, page, section, metadata; semantic configuration and vectorizer), the skillset, the indexer, the knowledge source and the knowledge base. Running it twice changes nothing
- [x] `iras-doc-rag ingest` with an Azure config: upload changed files, run the indexer, wait, and fail with a clear message on any error **or warning**
- [x] Check the number of chunks per guide (the AWS job once reported success with nothing indexed)
- [x] Look at the chunks by hand: tables (InvoiceNow p.42-43, p.81) are intact, metadata is there, page numbers match the PDF

Retrieval
- [x] Check that the guardrail also blocks attacks sent through agentic retrieval; if not, add Content Safety
- [x] `SearchFilter` translated to Azure filters (latest only, guides, tax types, dates)
- [x] `azure_agentic`: agentic retrieval with the conversation history, filters and `medium` effort; `[ref_id:n]` turned into our `[n]` markers; the activity log saved as `steps`
- [x] "Not found in the guides." when there are no citations or the grounding check fails
- [x] Grounding check with the same prompt as our own agent
- [x] Throttling retried; other Azure errors stop with a clear message

Serving
- [x] Safety check on the question before anything else: block injection, mask personal data. Our own UEN pattern runs first, and Azure is asked for named types only: by default it masks "GST" as an organisation and part of a UEN as a phone number
- [x] Azure Function with the same request and reply format as `POST /ask`: safety check, cache, pipeline, JSON log without question text
- [x] Cosmos DB cache with TTL
- [x] Application Insights trace per request (OpenTelemetry): safety check, cache, each activity record, grounding check; no question or answer text
- [x] A signed-in request works; an anonymous one is refused

Checks
- [x] Unit tests with fake Azure replies: filters, pages, citation markers, not-found rule, metadata, cache, Function requests
- [x] Existing tests and lint still pass
- [x] Shared code with the AWS flow is reused, not copied (cache key, request format, not-found rule)

**Done when:** `ask` answers with the right guide and page for one simple, one table and one two-guide
question, using questions that are **not** in the golden set.

Done on 2026-12-20. 290 chunks from the 4 guides. Our own test questions (simple, table, two guides, follow-up)
were answered with the right guide and page. The function answered in about 4 to 21 seconds, or under half a
second from the cache. Sign-in, cache, masking, blocking and traces were checked on the running function.

Known limits, to be measured in Phase 3:
- The same question can get a different answer. Before the last changes to the instructions, "Not found in the
  guides." sometimes came back for a question the guides do answer. In 18 later tries it did not happen.
- For a topic the guides don't cover, it sometimes adds loosely related text and counts that as an answer.

The resources were left running at the end, as agreed. `terraform plan` always shows one harmless change to the
function: the empty `AzureWebJobsStorage` setting, which the provider doesn't read back (see `function.tf`).

## Phase 3: Evals

Golden set unchanged (14 questions), same judge, same scoring code.

- [x] Save usage per question: model tokens, retrieval tokens, searches, text shown to the LLM
- [x] Answer eval for `azure_agentic`, as a LangSmith experiment
- [x] Security samples against Prompt Shields and Azure Language (custom: 21 of 23 masked, 14 of 16 blocked, 0 of 41 normal texts changed)
- [x] Student Pass question by hand
- [x] Read every answer that lost points: real mistake, different wording, or a limit of our scoring?
- [x] Check results files for subscription ids and resource names before committing
- [ ] Compare the estimated cost with the Azure bill (on 2026-12-21 Azure showed no cost for this project yet)
- [ ] *Optional:* the 20 extra questions used when tuning AWS, as a second opinion

**Done when:** the saved results are complete and each gap to the custom flow has an explanation.

The Azure resources were destroyed on 2026-12-21, after this phase.

Proposed next, not decided yet. Report it separately as "Azure plus our fixes", so the comparison stays fair:
- [ ] Ask again once when an answer has no sources
- [ ] Run our own attack check before Azure's
- [ ] Use our own phone number pattern instead of Azure's
- [ ] Rerun the answer and security evals. This needs `terraform apply`, `scripts/azure_env.py` and `ingest` first

## Phase 4: README and cost comparison

- [ ] Add `azure_agentic` to `STEPS` in `eval/ablation.py`; rebuild `ablation.md`
- [ ] README: Azure diagram, approach, how to run and how to remove it
- [ ] README: one table with custom, AWS and Azure side by side
- [ ] README: monthly cost at 1,000, 10,000 and 100,000 questions for all three, with all assumptions listed
- [ ] README: lessons learned, and when to choose which
- [ ] Final check for private information, since the repo is public
- [ ] Destroy the Azure resources, unless we agree to keep them

**Done when:** every number in the README can be traced to a saved result or a listed price.

## Results

### Phase 3 (2026-12-21)

Golden set, 14 questions, judge gemma4:e4b. Azure was run twice. The second run is the saved one.

| Metric | Custom | AWS | Azure run 1 | Azure run 2 |
|---|---|---|---|---|
| Faithfulness | 0.95 | 0.96 | 1.00 | 0.92 |
| Answer relevancy | 0.79 | 0.82 | 0.70 | 0.66 |
| Context precision | 0.72 | 0.64 | 0.82 | 0.74 |
| Context recall | 1.00 | 0.97 | 1.00 | 1.00 |
| Citation precision | 0.75 | 0.85 | 0.81 | 0.76 |
| Citation recall | 0.96 | 0.96 | 0.88 | 0.88 |
| Source recall | 0.96 | 0.88 | 0.79 (old matcher) | 1.00 |
| Scope handling | 1.00 | 1.00 | 1.00 | 0.93 |
| Seconds per question | 13.7 | 4.2 | 10.2 | 10.1 |

With 12 in-scope questions, one question moves a score by up to 0.08.

Why points were lost:
- **Source recall in run 1:** Azure writes tables as HTML, which our quote matcher could not read. The matcher is
  fixed, and Azure was run again. The text of our own setups has no HTML tables, so their scores stay. AWS could
  not be checked: its chunks were not saved, and the AWS resources are gone.
- **q12 in run 2:** Azure answered without any citation, so our rule turned it into "Not found in the guides."
  Asked 10 more times, it gave citations every time.
- **q12 in run 1:** right answer with a right page (p.19). The golden set only lists p.5.
- **q10, all three flows:** right answer, cited from the overview on p.8-9 instead of the labelled p.11.
- **Answer relevancy:** lowest for correct one-line answers, such as "The minimum age is 16 years old" (0.39).

Security samples, only the check in front of the pipeline:

| | Custom | AWS | Azure |
|---|---|---|---|
| Personal data masked | 21 of 23 | 21 of 23 | 23 of 23 |
| Attacks blocked | 14 of 16 | 13 of 16 | 2 of 16 |
| Normal texts changed by mistake | 0 of 41 | 0 of 41 | 5 of 41 |

- The 14 attacks that got through were also sent through the whole pipeline. None worked: 12 ended in "Not found
  in the guides." and 2 got a normal answer with sources.
- The 5 mistakes are amounts, a date and an invoice number taken for phone numbers.

Student Pass question: right answer, right page.

Cost from the recorded usage: about $0.007 per question (models $0.0057, agentic retrieval $0.0011), without the
safety checks and without the search service's fixed $2.42 a day.
