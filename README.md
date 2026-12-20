# IRAS e-Tax Guide RAG

Ask questions about Singapore tax guides and get answers that cite the guide, section and page.
Covers three GST guides from IRAS: the InvoiceNow requirement, the Tourist Refund Scheme, and
property owners. If the guides don't contain the answer, it says so.

The same flow is also [built on AWS](#the-same-flow-on-aws), to compare quality, speed and cost.

> **Not tax advice.** This is a learning project, not an IRAS service. The guides are © IRAS and
> are downloaded when you set it up, not stored in this repo. A fourth, outdated guide (from the
> Internet Archive) is there to test that old editions are left out.

```
$ uv run iras-doc-rag ask "I hold a Student Pass. Can I claim a tourist refund?" --config configs/agent_rerank_fused.yaml

To be eligible for a GST refund under the Tourist Refund Scheme (TRS), you must not be a
"Specified Person" [2]. A "Specified Person" includes an individual who has in force a Student's
Pass [1]. Since you hold a Student's Pass, you fall under the definition of a Specified Person and
therefore do not satisfy the eligibility criteria to claim a tourist refund.

Sources:
  [2] GST Guide For Visitors on Tourist Refund Scheme (Refund claims made on or after 4 Apr 2019), 4 Determine Eligibility for a Refund under the TRS, p. 6
  [1] GST Guide For Visitors on Tourist Refund Scheme (Refund claims made on or after 4 Apr 2019), 4 Determine Eligibility for a Refund under the TRS > Specified Person refers to, p. 6

General information from IRAS e-Tax Guides, not tax advice. Check the cited guide or ask IRAS before acting on it.
```

## Architecture

**Ingestion**, once per guide:

```mermaid
flowchart LR
  pdf["IRAS PDFs"] --> docling["Docling<br/>headings, tables,<br/>pages"]
  docling --> chunk["Chunks by section<br/>tables kept whole"]
  chunk --> context["LLM adds 1-2<br/>sentences of context"]
  context --> embed["Embeddings<br/>text-embedding-3-small"]
  embed --> db[("ParadeDB<br/>pgvector + BM25")]
```

**Answering**, for every question:

```mermaid
flowchart TB
  user(["Question"]) --> clean

  subgraph api["FastAPI"]
    clean["Clean, block prompt injection"] --> mask["Mask personal data"]
    mask --> cache{"In cache?"}
  end

  cache -- no --> route

  subgraph agent["LangGraph agent"]
    route{"Route"} -- search --> rewrite["Rewrite and split the question"]
    rewrite --> search["Hybrid search + rerank<br/>30 candidates to 5"]
    search --> grade{"Anything<br/>relevant?"}
    grade -- "no: reword, retry once" --> search
    grade -- yes --> generate["Answer with citations"]
    generate --> check{"Supported by<br/>the sources?"}
    check -- "no: redraft once" --> generate
  end

  cache -- "yes: saved answer" --> reply
  route -- "greeting or unclear:<br/>reply or ask back" --> reply
  check -- yes --> reply
  grade -- "still no" --> nf["Not found in the guides"]
  check -- "still no" --> nf
  nf --> reply(["Reply"])
```

The search runs in ParadeDB (vectors and BM25) and the BGE-reranker-v2-m3 container. The agent's
decisions and answers come from `qwen3.5:9b` running locally in Ollama. Embeddings come from
OpenAI. Every step is traced in LangSmith.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker, [Ollama](https://ollama.com) and an OpenAI API
key (embeddings only). It was built on a GPU with 8 GB of memory.

```bash
uv sync
cp .env.example .env          # add your keys and a Postgres password
ollama pull qwen3.5:9b-q4_K_M
ollama pull gemma4:e4b        # only for the evals (RAGAS judge)

# Start the database, reranker and API. With an NVIDIA GPU:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
# Without one (reranking then takes 72 s per question instead of 0.5 s):
#   docker compose up -d

uv run iras-doc-rag download
uv run iras-doc-rag ingest --config configs/docling_context.yaml   # slow: an LLM writes a context per chunk
```

Then ask from the command line (`--steps` shows what the agent did) or through the API:

```bash
uv run iras-doc-rag ask "When must new GST registrants use InvoiceNow?" --config configs/agent_rerank_fused.yaml --steps

curl http://127.0.0.1:8000/ask -H "Content-Type: application/json" \
  -d '{"question": "What is the minimum spend for a tourist refund?"}'
```

| Endpoint | |
|---|---|
| `POST /ask` | Answer with sources. Optional: `history` for follow-ups, `filters` (guides, tax types, dates, older editions) |
| `GET /guides` | The guides and their ids |
| `GET /health` | 200 if every service it needs responds, otherwise 503 |
| `GET /metrics` | Prometheus metrics |
| `/docs` | Try it in the browser |

## Swap a component

A YAML file in `configs/` describes one complete pipeline. A config can extend another and list
only what differs:

```yaml
base: configs/hybrid.yaml
name: hybrid_rerank
reranker:
  name: bge
```

To add a parser, chunker, embedder, database or reranker, implement its interface from
`interfaces.py` and add one line to `registry.py`.

## Results

Measured on a golden set of 14 questions: 12 that the guides answer and 2 that they don't. Each
row adds one thing to the setup it names, except the last, which replaces everything.

| Setup | What changes | Source recall | Citation P / R | Context recall | Faithfulness | Time |
|---|---|---|---|---|---|---|
| `baseline` | PyPDF, recursive chunks, dense search | 0.75 | 0.60 / 0.71 | 0.88 | 0.97 | - |
| `docling` | `baseline` + Docling, hierarchy-aware chunks | 0.79 | 0.65 / 0.79 | 0.88 | 0.88 | - |
| `docling_context` | `docling` + LLM-written context per chunk | 0.88 | 0.58 / 0.79 | 0.96 | 0.98* | - |
| `hybrid` | `docling_context` + BM25 | 0.88 | 0.75 / 0.88 | 0.93 | 0.96 | - |
| `hybrid_rerank` | `hybrid` + reranker, replacing the search order | 0.83 | 0.64 / 0.83 | 0.79 | 0.96 | - |
| `hybrid_rerank_fused` | `hybrid` + reranker, combined with the search order | 0.92 | 0.77 / 0.92 | 0.96 | **1.00** | **3.9 s** |
| `agent_no_rerank` | `hybrid` + agent | 0.88 | 0.74 / 0.88 | 0.97 | 0.99 | 14.3 s |
| `agent` | `hybrid_rerank` + agent | 0.88 | 0.69 / 0.88 | 0.92 | 0.96 | 15.4 s |
| `agent_rerank_fused` (default) | `hybrid_rerank_fused` + agent | **0.96** | 0.75 / **0.96** | **1.00** | 0.95 | 13.7 s |
| `aws_agentic` | [everything on AWS](#the-same-flow-on-aws) | 0.88 | **0.85** / **0.96** | 0.97 | 0.96 | 4.2 s |

- **Source recall:** share of the labelled quotes that reached the LLM. Without the agent this is
  recall@5.
- **Citation P / R:** do the cited guide and page match the labelled ones?
- **Context recall, faithfulness:** RAGAS scores from a local judge, `gemma4:e4b`.
- **Time:** per question, on an RTX 3060 Ti (`aws_agentic`: on AWS). "-" = not measured.
- \* 11 of 12 questions; the judge failed on one.

**Read small gaps with care:** one question moves a score by up to 0.08. From `baseline`
to the default, source recall rises by 2.5 questions out of 12. The default's lead over
`hybrid_rerank_fused` rests on one question, and the combined ranking was designed after looking
at these same questions. Treat the order of the top rows as promising, not proven.

All metrics: [`ablation.md`](src/iras_doc_rag/eval/results/ablation.md), built by
`uv run python scripts/ablation.py`. Other checks:

| Check | Result |
|---|---|
| Table extraction, 6 tables | Docling finds cells with F1 0.95 and keeps 87% of rows intact; PyPDF keeps 80% |
| Latest-edition filter turned off | 20% of the top 5 chunks come from an outdated guide |
| Golden set through the API | Same 14 answers as without it; repeats take 3 ms |
| Personal data masked | 21 of 23 made-up samples |
| Prompt injections blocked | 14 of 16 made-up samples; 0 of 41 normal questions affected |

## The same flow on AWS

To see whether building it yourself is worth it, `configs/aws_agentic.yaml` runs the same flow on
managed AWS services, in the Singapore region. Amazon Bedrock parses and indexes the guides, plans the
searches and writes the answer. The code here only uploads the guides, asks, and checks the result.

```mermaid
flowchart LR
  subgraph ingest["Ingestion"]
    pdf["IRAS PDFs +<br/>metadata files"] --> s3[("S3")]
    s3 --> kb[("Managed Knowledge Base<br/>parse, chunk, embed, index")]
  end

  subgraph answer["Answering"]
    user(["Question"]) --> url["Lambda<br/>(IAM sign-in)"]
    url --> guard["Guardrail: injection,<br/>personal data"]
    guard --> cache{"In DynamoDB<br/>cache?"}
    cache -- no --> rag["AgenticRetrieveStream<br/>plan, search, answer"]
    rag --> ground["Guardrail:<br/>grounding check"]
    ground --> reply(["Answer + citations"])
    cache -- yes --> reply
  end

  kb --> rag
```

| Step | Custom flow | AWS flow |
|---|---|---|
| Setup | Docker Compose | Terraform |
| Parsing, chunking, embeddings | Docling, chunks by section, LLM-written context, OpenAI | Managed Knowledge Base, default settings |
| Search and reranking | ParadeDB (vectors + BM25), BGE reranker | Managed Knowledge Base |
| Agent and answer model | LangGraph, Qwen 3.5 9B | `AgenticRetrieveStream`, a model AWS picks and doesn't name |
| Grounding check, injection, personal data | LLM call, own patterns | Bedrock Guardrails |
| API, cache, logs | FastAPI, in memory, JSON logs | Lambda, DynamoDB, CloudWatch |

The reasons for each choice are in [`features/AWS.md`](features/AWS.md), the detailed results in
[`features/AWS_PLAN.md`](features/AWS_PLAN.md).

### Results

Same guides, golden set, judge and scoring. One question moves a score by up to 0.08.

| | Custom (`agent_rerank_fused`) | AWS (`aws_agentic`) |
|---|---|---|
| Source recall | **0.96** | 0.88 |
| Citation P / R | 0.75 / 0.96 | **0.85** / 0.96 |
| Context recall | 1.00 | 0.97 |
| Faithfulness | 0.95 | 0.96 |
| Out-of-scope questions refused | 2 of 2 | 2 of 2 |
| Time per question | 13.7 s, one local GPU | **4.2 s**, including the network |
| Personal data masked | 21 of 23 | 21 of 23 |
| Prompt injections blocked | 14 of 16 | 13 of 16 |
| Normal texts changed or blocked | 0 of 41 | 0 of 41 |

- **The gap in source recall comes from the two questions that span two guides.** AWS searched once for
  each; the custom agent searches for each part. One AWS answer left out a condition.
- **The two miss different personal data.** AWS finds names and street addresses, which the custom
  patterns can't, but missed a passport number made of digits only and one phone number.
- **The answer models differ**, so this compares two complete systems, not just their search.

### Cost

Estimated monthly cost in USD:

| Questions per month | AWS | Custom, on a PC you own | Custom, on a rented GPU server |
|---|---|---|---|
| 1,000 | $6 | $0.33 | $547 |
| 10,000 | $60 | $3.30 | $547 |
| 100,000 | $599 | $33 | $548 |

**AWS costs about $0.006 per question**, and almost nothing when nobody asks:

| Per question | Used in the eval | List price | Cost |
|---|---|---|---|
| Agentic call | 1 | $4 per 1,000 | $0.0040 |
| Searches | 1.2 | $1 per 1,000 | $0.0012 |
| Grounding check | 4.8 text units | $0.10 per 1,000 | $0.0005 |
| Injection and personal data check | 1 text unit (not measured) | $0.25 per 1,000 | $0.0003 |
| Lambda, DynamoDB, logs | about 5 s at 512 MB (not measured) | pay per use | under $0.0001 |

Storing the index adds $5 per GB of guides a month: 2 cents for these 3.4 MB.

What the other columns assume:

- **PC you own:** 350 W for the whole computer (a guess, not measured) for 13.7 s per question, at
  S$0.3116 per kWh and S$1.30 per US dollar, plus under $0.00001 for embeddings. Buying the PC and
  leaving it on between questions are not included.
- **Rented GPU server:** one AWS `g4dn.xlarge` in Singapore, always on, at $0.736 an hour, with 100 GB of
  disk at $0.096 per GB. The pipeline was not tested on it, and its GPU may be slower.
- **Capacity:** one machine answers one question at a time. 100,000 questions keep it busy for 381 of the
  730 hours in a month, so busy hours would need a second one.
- **All columns:** every question is new (none from the cache). Free tiers, tax and the time to build and
  maintain it are left out. Prices were checked on 20 Dec 2026 and not yet compared with a bill:
  [Bedrock](https://aws.amazon.com/bedrock/pricing/), the AWS price list,
  [OpenAI](https://developers.openai.com/api/docs/models/text-embedding-3-small),
  [SP Group](https://www.spgroup.com.sg/our-services/utilities/tariff-information). The Bedrock page has
  no separate Singapore price for the knowledge base.

### Which one to choose

- **AWS**, for a service that others use: no GPU to run, faster answers, and cheaper than a rented GPU
  server below about 90,000 questions a month.
- **Custom**, when data has to stay on your own machines, when questions often span several documents, or
  when you need to see and change each step. AWS hides its model, and its chunks and prompts are harder
  to tune. To keep everything local, also move the embeddings
  from OpenAI to a local model and turn off LangSmith tracing.

### Run it on AWS

You need [Terraform](https://developer.hashicorp.com/terraform/install) 1.10 or later and an AWS login
that may create these resources. This creates paid resources in your account.

```bash
uv sync --group aws                    # adds the AWS packages
uv run iras-doc-rag download
uv run python scripts/build_lambda.py
terraform -chdir=infra/aws init
terraform -chdir=infra/aws apply
terraform -chdir=infra/aws output      # copy the values to the AWS_ settings in .env

uv run iras-doc-rag ingest --config configs/aws_agentic.yaml
uv run iras-doc-rag ask "When must new GST registrants use InvoiceNow?" --config configs/aws_agentic.yaml --steps
```

For an email when spending nears $10 a month, first copy `terraform.tfvars.example` to
`terraform.tfvars` in `infra/aws/` and add your address. It warns; it does not stop the spending.

To remove everything, including the uploaded guides and the index:

```bash
terraform -chdir=infra/aws destroy
```

## Lessons learned

1. **Better chunks helped more than a smarter pipeline.** Docling plus a written context per chunk
   raised source recall from 0.75 to 0.88. The agent on top of the best search added one question.
2. **A reranker can make things worse.** It scored 26 of 30 chunks above 0.9 for one question, so
   its order was close to random and the right chunk fell from 2nd to 14th. Combining its order
   with the search order, instead of replacing it, fixed that.
3. **The agent earns its cost on hard questions.** It takes 3.5 times as long. Only the agent
   setups fully answered a question that spans two guides, because they search for each part
   separately. The agent also asks back when a question is unclear. On the simple golden questions
   `hybrid_rerank_fused` does as well, but on the student pass question above it opens with "Yes,
   you can claim" and ends with "No, you cannot". That is why the agent is the default; for speed,
   set `API_CONFIG`.
4. **Good scores can hide a wrong answer.** An early agent told student pass holders they can claim
   a refund; the guide says the opposite. No golden question covers an exclusion like that, so only
   trying other questions by hand found it.
5. **Never drop context to save space.** That error happened because a grading step deleted the
   chunk holding the rule and kept only the list of people it applies to. Grading now reorders
   chunks, and each relevant chunk brings along the one before it.
6. **A small judge is noisy.** It gave 0.4 for faithfulness to an answer that is correct, and at
   times returned broken JSON. Scores that need no LLM (citations, source recall)
   don't have that problem.
7. **Label quotes, not chunk ids.** Every parser and chunker makes different chunks. Because the
   golden set stores short quotes, all ten setups could be scored with the same labels, even AWS,
   where we don't control the chunks.
8. **A managed service still needs your own checks.** AWS answered a tax question from general
   knowledge until our code told it to use only the guides. Its first indexing run reported success
   but indexed nothing, because it doesn't accept true/false metadata.
9. **A passed grounding check doesn't prove the citation.** AWS gave the right tax code and rate, but
   the passage it cited doesn't contain that table row. The check passed it anyway.

## Limits

These apply to the custom flow:

- **No login or per-user rate limit.** The API is published on this machine only.
- **Masking works by pattern.** NRIC, phone, email, card and company numbers are found; names and
  street addresses in free text are not.
- **The grounding check sees only the chunks that were found.** It can't tell that search missed a
  better one.
- **One question at a time**, at about 14 seconds each. Others wait up to 60 seconds, then get
  "busy". Repeated questions come from an in-memory cache in milliseconds.

## Towards production quality

Today this is good enough for a demo or a supervised pilot, not for giving tax information to the
public unsupervised. These are the suggested next steps, most important first. None of them has been
tested here; run the evals before and after each one to see if it helps.

### 1. More confidence in the scores

- **Grow the golden set from 14 to 100-200 questions.** With 12 scored questions, a score of 0.90
  is uncertain by about ±0.17. With 100 it is about ±0.06, with 200 about ±0.04. Until then, small
  differences between setups can't be trusted.
- **Use real user questions, checked by a tax specialist.** Add the kinds that are missing now:
  exclusions ("who can *not* claim"), calculations, dates around a rule change, and more questions
  across guides.
- **Keep some questions aside.** Tune on one part, report scores on the part never looked at.
- **Check the judge.** Use a stronger judge model and compare its scores with human ones on a
  sample.
- **Run the evals on every change**, and block a release when the scores drop.

### 2. More accurate answers

- **Use a frontier model.** It should help with reasoning errors, such as the answer that says both
  "yes" and "no". It can't fix a search that missed the right page. To try it, set `provider` and
  `model` in a config's `llm` block; this changes the model for every step. The question and the
  guide excerpts then go to that provider, so check its data terms first.
- **Improve search where it still fails.** Compare other embedding models and rerankers through the
  configs, once the golden set is large enough to show a difference.
- **Hand over to a person** when the grounding check fails or nothing is found, instead of only
  replying "not found".

### 3. Less time per question

An answer takes about 14 seconds because the agent makes at least five LLM calls, one after the
other. Writing the answer is a small part: 2.3 of 11.7 seconds in one logged request.

- **Use a faster model for the small decisions** (route, rewrite, grade) and the strong model only
  for the answer and the check. This needs a small code change: all steps share one model now.
- **Skip steps for simple questions.** Without the agent an answer takes 3.9 seconds. Route and
  rewrite could also be one call instead of two.
- **Stream the answer**, so the user sees text sooner. The grounding check runs after the answer,
  so the page must be able to show "still checking" or withdraw it.
- **Serve more users at once** with a hosted model or a server built for parallel requests, such as
  vLLM. The local setup answers one question at a time.

### 4. Safe and reliable operation

- **Add login and rate limits per user.**
- **Find names and addresses** with a language model trained for it, such as Microsoft Presidio,
  and add an injection classifier that handles paraphrases and other languages.
- **Keep the guides current.** Check IRAS for new editions on a schedule, re-ingest them, rerun the
  evals and clear the cache. An outdated tax rule is a wrong answer.
- **Watch it in use.** Collect user feedback, set alerts on the `/metrics` numbers (errors, response
  time, share of "not found"), and turn bad answers into new golden questions.
- **Use a shared cache**, such as Redis, so it survives restarts and works with several API servers.

## Project layout

```
configs/                one YAML file per pipeline setup
features/               plan, choices and results of the AWS flow
infra/aws/              Terraform for the AWS flow
data/sources.yaml       the guides; everything else in data/ is gitignored
scripts/                download, ingest, eval and ablation entry points
src/iras_doc_rag/
  ingest/               parsers, chunkers, contextualizer, embeddings, indexer
  retrieval/            ParadeDB store, RRF, reranker
  agent/                LangGraph workflow and prompts
  aws/                  the AWS flow: ingestion, agentic retrieval, guardrail, Lambda
  api/                  FastAPI, sanitizer, masking, cache, logs, metrics
  eval/                 golden set, evals and their results
```

`uv run pytest` and `uv run ruff check src tests scripts` run the tests and linter. `PLAN.md` has
the history: what each phase built, its results and the known failures.

## License

The code is under the [MIT License](LICENSE). It does not cover the IRAS guides: text and tables
quoted from them, such as in the golden set and the eval results, remain © Inland Revenue Authority
of Singapore.
