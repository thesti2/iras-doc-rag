# Instructions
Create another RAG flow with the features Azure offers, following its recommended practices, for the same
flow as this custom RAG, so the two can be compared. It follows the same steps as the AWS flow in
[`AWS.md`](AWS.md).

The tasks are in [`AZURE_PLAN.md`](AZURE_PLAN.md). Stop after each phase for review.

# Approach

One Azure setup, `azure_agentic`: Azure plans the searches, runs them, checks whether the results are good
enough, searches once more if not, and writes the answer. This is **agentic retrieval** in Azure AI Search
(also called Foundry IQ). It is compared with the custom default, `agent_rerank_fused`, and with
`aws_agentic`.

```mermaid
flowchart LR
  subgraph ingest["Ingestion"]
    pdf["IRAS PDFs +<br/>metadata"] --> blob[("Blob Storage")]
    blob --> indexer["Indexer: Content Understanding<br/>parses and chunks, then embeds"]
    indexer --> index[("Search index")]
  end

  subgraph answer["Answering"]
    user(["Question"]) --> func["Azure Function<br/>(sign-in required)"]
    func --> guard["Prompt Shields,<br/>personal data"]
    guard --> cache{"Cosmos DB<br/>cache"}
    cache -- miss --> rag["Agentic retrieval<br/>plan, search, rerank, answer"]
    rag --> ground["Grounding check<br/>(LLM call)"]
    ground --> reply(["Answer + citations"])
    cache -- hit --> reply
  end

  index --> rag
```

# Technology stack

| Step | Custom flow | AWS flow | Azure flow |
|---|---|---|---|
| Infrastructure | Docker Compose | Terraform | Terraform; index and knowledge base created by our code |
| Source files | `data/raw/` | S3 + metadata files | Blob Storage, with the metadata set on each file |
| Parsing | Docling | Smart Parsing | Content Understanding skill: tables as Markdown, page numbers |
| Chunking | By section, tables kept whole | Fixed size | Same skill, semantic chunking |
| Context per chunk | Written by an LLM | No equivalent | Not used (a custom prompt skill could do it) |
| Embeddings | OpenAI `text-embedding-3-small` | Managed, not named | `text-embedding-3-small`, hosted by Azure |
| Vector and keyword search | ParadeDB: pgvector + BM25 + RRF | Managed store | Azure AI Search, hybrid search |
| Reranking | BGE-reranker-v2-m3 | Managed reranker | Semantic ranker |
| Metadata filter | SQL filter | Filter per request | Filter per request (`filterAddOn`) |
| Agent | LangGraph | `AgenticRetrieveStream` | Agentic retrieval, reasoning effort `medium` |
| Answer model | Qwen 3.5 9B, local | Chosen by AWS, not named | **`gpt-5.6-luna`**, chosen by us |
| Grounding check | LLM call | Guardrails | LLM call |
| Injection | Own patterns | Guardrails | Prompt Shields |
| Personal data | Own patterns | Guardrails | Azure Language, plus our own pattern for UEN |
| API | FastAPI container | Lambda | Azure Functions (Flex Consumption) |
| Cache | In memory | DynamoDB | Cosmos DB serverless with expiry (TTL) |
| Logs and metrics | JSON logs, Prometheus | CloudWatch | Azure Monitor (Application Insights) |
| Traces per question | LangSmith | Trace in the API reply | Activity log in the API reply, sent to Application Insights; LangSmith for evals |
| Access | API keys in `.env` | IAM roles | Managed identity and Entra ID, no stored keys |
| Evals | Golden set, RAGAS, LangSmith | The same | The same |

Why these choices:

- **Region: Singapore (`southeastasia`).** Agentic retrieval with `medium` effort, the semantic ranker,
  Content Understanding and Azure Functions (Flex Consumption) are offered there. The models use "Global
  Standard" deployments, so Azure may process a request in another region. The guides are public.
- **Our own index instead of the automatic one.** Azure can create the index itself from a Blob "knowledge
  source", but its documentation does not say that page numbers and our metadata are kept. With our own index
  definition, Azure still parses, chunks, embeds and searches, and each chunk has `page` and `is_latest`.
- **`medium` effort** is the closest match to our agent: it checks the results and may search once more.
  `low` plans and searches only once.
- **`gpt-5.6-luna`** is the cheapest newer model we compared on Azure's list for the stable API.
  `gpt-5.4-mini` is older and costs almost four times as much. `gpt-6-luna` is cheaper still, but agentic
  retrieval supports it only in a preview API. Chosen before any test, not tuned.
- **Microsoft Foundry hosts the AI parts:** one Foundry resource for the models, Prompt Shields and Content
  Understanding. Search is Azure AI Search (Foundry IQ). **Foundry Agent Service is not used:** agentic
  retrieval already plans, searches and answers, so an agent on top would add another model call and one more
  difference to explain.
- **Basic tier, not Free.** The guides would fit the free tier, but there the knowledge base needs a stored
  key to reach the model. Basic can use a managed identity. It costs about $2.40 a day, so it is **destroyed
  after each working session** and created again when needed.
- **No Azure grounding detection.** It is in preview, not offered in Singapore, and retires on 30 April 2027.
- **No Azure OpenAI personal data filter.** It checks only the model's output and can't mask.

# Observability

| Question to answer | Where to look |
|---|---|
| What did the agent do for this question? | The **activity log** in each reply (`includeActivity`): the searches it ran, filters, number of results, tokens and time per step |
| Why was this request slow, or why did it fail? | **Application Insights**: one trace per request, with a step for the safety check, cache, retrieval and grounding check |
| Is the search service healthy? | **Azure Monitor** metrics: latency, queries per second, throttled queries |
| Did indexing work? | `iras-doc-rag ingest` stops on any error or warning; the indexer status in Azure has the details |
| Are the answers good? | **LangSmith** and RAGAS, unchanged |

- **Azure's documentation does not show agentic retrieval appearing in traces by itself.** Our code therefore
  turns each activity record into a step in the Application Insights trace.
- **No question or answer text in the logs or traces of the deployed API**, as in the custom and AWS flows.
  The activity log contains the search text, so only counts, tokens and times are sent on. Evals keep the full
  text, because their questions are ours.

# What makes the comparison fair

- The same four PDFs (including the outdated edition), 14 questions, judge (`gemma4:e4b`) and scoring code.
- The same embedding model as ours, so one thing fewer differs than with AWS.
- The answer models still differ, so source recall and citations stay the main scores.
- Text shown to the LLM, tokens and searches are saved per question.
- No tuning against the golden questions. Settings start at Azure's defaults.
- One run per setup. One question moves a score by up to 0.08, so small gaps mean nothing.

# To confirm while building

Not settled by the documentation:

- What Azure answers when the guides don't have the answer, and whether `answerInstructions` can enforce
  "Not found in the guides."
- Whether the Prompt Shields on our model also check questions sent through agentic retrieval. If not, use a
  separate Content Safety resource. The nearest regions that offer it are Japan East, Australia East and
  South India.
- Whether page numbers are the PDF's own count, as our citations need.

Settled in Phase 1 (2026-12-20):

- Personal data detection works in Singapore. It found both FIN numbers we tried (F and G) as well as an NRIC.
- With its default settings it also masks "GST" as an organisation, so we must name the types to look for.
- Read back from Azure, our guardrail shows only the filters we listed, none from its base policy.

Settled in Phase 2 (2026-12-20):

- Azure can report "success" for an indexing run that had problems. One guide has no edition, and Azure only
  gave a warning about it. Ingestion therefore stops on warnings too.
- Prompt Shields also works as a separate call in Singapore, so attacks are stopped before anything is searched.
  The guardrail on the model blocks attacks inside agentic retrieval as well.
- Azure needs to be told that every question is about Singapore tax. Otherwise it also searches for other
  countries' GST. It also needs to be told which language to answer in: some English questions got an answer in
  Chinese or Tamil.
- The search service's request log stores the search texts, so it is switched off. Only its metrics are kept.
- One question uses about 20,000 to 35,000 model tokens. With our limit of 100,000 tokens a minute, that is
  about 3 to 5 questions a minute. Above that, Azure replies "too many requests" and we retry, then give up.

# Cost

List prices in USD for Singapore from the Azure price list, checked 2026-12-20.

| Item | Price |
|---|---|
| Azure AI Search, Basic | $0.101 per hour: $2.42 a day, about $74 a month, also when idle |
| Agentic retrieval | $0.022 per million tokens. The pricing page shows the first 50 million a month as free |
| Semantic ranker | First 1,000 requests a month free, then $1 per 1,000 |
| `gpt-5.6-luna` (Global) | $0.20 per million input tokens, $1.20 per million output tokens |
| Content Understanding, standard | $5 per 1,000 pages. The 4 guides have 211 pages: about $1 each time they are indexed, plus small token charges |
| Azure Language | About $1 per 1,000 text records (1 record = up to 1,000 characters) |
| Functions, Cosmos DB, Blob Storage, logs | Pay per use, very small at this volume |

- **One eval run should cost less than $1**: even with 20,000 input and 3,000 output tokens per question,
  14 questions cost about $0.11. Phase 3 measures the real number.
- **The biggest risk is forgetting to destroy the search service.** A budget alert at $10 a month warns about
  it, but does not stop it.

# Phase 1
Set up the Azure infrastructure with Terraform

- Terraform in `infra/azure/`: one resource group for everything, storage, search service, models, safety
  services, identities and roles, logs and a budget alert.
- State and variable files stay out of git, because the repo is public.
- `terraform destroy` removes everything. Other resources in the subscription are never touched.

# Phase 2
Build the same flow as the custom RAG, for ingestion and retrieval

- Ingestion: upload the guides, create the index and indexer, run it, wait, and report failed files.
- Retrieval: `azure_agentic`, behind the existing `RAGPipeline` interface, so `ask` and the evals work as usual.
- Serving: safety checks, cache, Azure Function and logs.

# Phase 3
Run the same evals, and record the actual usage per question for the cost comparison

# Phase 4
Update the README: results, stack, approach and monthly cost for custom, AWS and Azure side by side

# References
- [Agentic retrieval](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-overview), [reasoning effort](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-set-retrieval-reasoning-effort) and [answers](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-answer-synthesis)
- [Knowledge base and supported models](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-create-knowledge-base)
- [Using our own index](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-search-index) and [what it needs](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-create-index)
- [Content Understanding skill](https://learn.microsoft.com/en-us/azure/search/cognitive-search-skill-content-understanding)
- [Search regions](https://learn.microsoft.com/en-us/azure/search/search-region-support) and [limits](https://learn.microsoft.com/en-us/azure/search/search-limits-quotas-capacity)
- [Content Safety regions](https://learn.microsoft.com/en-us/azure/ai-services/content-safety/region-availability) and [retirement notice](https://learn.microsoft.com/en-us/azure/ai-services/content-safety/overview)
- [Personal data categories](https://learn.microsoft.com/en-us/azure/ai-services/language-service/personally-identifiable-information/concepts/entity-categories)
- [Azure AI Search pricing](https://azure.microsoft.com/en-us/pricing/details/search/)
