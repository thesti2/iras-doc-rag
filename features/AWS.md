# Instructions
Create another RAG flow using the common and best practices and approach fully using the features offered from AWS for the same flow as this custom RAG flow for comparison purpose.
Build the feature into phases and enrich this document related to the features or technology stack to be used from AWS. Create another plan markdown file with the breakdown of tickable task of each phases,
after completing build of each phases, tick all the tasks that are completed.

The tasks are in [`AWS_PLAN.md`](AWS_PLAN.md). Stop after each phase for review.

# Approach

One AWS setup, `aws_agentic`: AWS plans the searches, runs them, judges whether it has enough, and
writes the answer (`AgenticRetrieveStream`). It is compared with the custom default,
`agent_rerank_fused`, which works the same way.

It uses an Amazon Bedrock **Managed Knowledge Base**, the type AWS recommends for new RAG work and the
only type that supports agentic retrieval.

```mermaid
flowchart LR
  subgraph ingest["Ingestion"]
    pdf["IRAS PDFs +<br/>metadata files"] --> s3[("S3")]
    s3 --> kb[("Managed Knowledge Base<br/>parse, chunk, embed, index")]
  end

  subgraph answer["Answering"]
    user(["Question"]) --> url["Lambda function URL<br/>(IAM sign-in)"]
    url --> guard["Guardrails: injection,<br/>personal data"]
    guard --> cache{"DynamoDB<br/>cache"}
    cache -- miss --> rag["AgenticRetrieveStream<br/>plan, search, answer"]
    rag --> ground["Guardrails:<br/>grounding check"]
    ground --> reply(["Answer + citations"])
    cache -- hit --> reply
  end

  kb --> rag
```

# Technology stack

| Step | Custom flow | AWS flow |
|---|---|---|
| Infrastructure | Docker Compose | Terraform |
| Source files | `data/raw/` | S3, with one `<file>.pdf.metadata.json` per guide |
| Parsing | Docling | Smart Parsing (managed) |
| Chunking | By section, tables kept whole | Fixed size, 300 tokens with 20% overlap (the AWS default) |
| Context per chunk | Written by an LLM | No equivalent found for managed knowledge bases |
| Embeddings | OpenAI `text-embedding-3-small` | Managed embedding model |
| Vector and keyword search | ParadeDB: pgvector + BM25 + RRF | Managed store, hybrid search always on |
| Reranking | BGE-reranker-v2-m3 | Managed reranker |
| Metadata filter | SQL filter on `is_latest` etc. | Filter on the same fields from the metadata files |
| Agent | LangGraph | `AgenticRetrieveStream`, managed model |
| Answer model | Qwen 3.5 9B, local | Chosen by AWS (`foundationModelType: MANAGED`), not disclosed |
| Grounding check | LLM call | Guardrails contextual grounding |
| Injection and personal data | Own patterns | Guardrails: prompt attack filter, PII filter, regex for NRIC/FIN and UEN |
| API | FastAPI container | Lambda with a function URL |
| Cache | In memory | DynamoDB with expiry (TTL) |
| Logs and metrics | JSON logs, Prometheus | CloudWatch |
| Access | API keys in `.env` | IAM roles, no stored keys |
| Evals | Golden set, RAGAS, LangSmith | The same, unchanged |

Why these choices:

- **Region: Singapore (`ap-southeast-1`).** Managed Knowledge Base is offered there. The guardrail's
  Standard tier may check text in other Asia Pacific regions.
- **The guardrail runs as its own call** before and after the agentic call. Attached to the agentic call
  it can only block, so a question with a phone number would be refused instead of masked.
- **Function URL, not API Gateway.** An API Gateway HTTP API stops a request after 30 seconds, and
  agentic retrieval may take longer. IAM sign-in keeps the URL closed to the public.
- **No custom encryption keys.** The guides are public and AWS encrypts stored data by default. A
  customer-managed key would add cost without a benefit here.
- **Evals call the pipeline directly**, as they do for the custom flow, not through the API.

# What makes the comparison fair

- The same four PDFs (including the outdated edition), golden set of 14 questions, judge
  (`gemma4:e4b`) and scoring code.
- **Text shown to the LLM is reported per question.** AWS may return more chunks, or expand to a whole
  document, which makes source recall easier to score.
- **Page numbers come from our own page text** if AWS returns none: find the returned text in
  `data/parsed/pypdf/` and use that page.
- **The answer models differ** and AWS does not name its model, so a gap in faithfulness is not proof of better search. Source recall
  and citations are the main scores.
- No tuning against the golden questions. Thresholds start at AWS's suggested values (grounding 0.7).
- Response time from AWS includes the network; ours is limited by one GPU. Report both with that note.

# Known gaps to measure

- **Tables may be split** by fixed-size chunks (questions q06, q07, q08).
- **No "ask the user to clarify" step** found in agentic retrieval.
- **"Not found in the guides":** AWS may word a refusal differently. Our code returns this reply when the
  answer has no citations or fails the grounding check.

# Cost

List prices in USD, checked 2026-12-20. Guardrail prices are for Singapore, from the AWS price list. The
knowledge base prices come from the Bedrock pricing page; the price list has no Singapore entry for them,
so they still have to be checked against a bill.

| Item | Price |
|---|---|
| Index storage (includes parsing, embeddings) | $5 per GB of source files per month |
| `AgenticRetrieveStream`, managed model | $4 per 1,000 calls, plus $1 per 1,000 searches it makes (includes reranking) |
| Guardrails, per 1,000 text units (1 unit = up to 1,000 characters) | Prompt attack $0.15, personal data $0.10, grounding $0.10; regex filters are free |
| Lambda, DynamoDB, S3, CloudWatch | Pay per use, very small at this volume |

The guides are about 3.4 MB, so storage is around 2 cents a month. One eval run cost about 8 cents,
estimated from its recorded usage. The README has the monthly comparison with the custom flow. A budget alert at $10 a month guards against mistakes.

# Phase 1
Setup AWS infrastructure to enable RAG flow in AWS using terraform

- Terraform in `infra/aws/`: S3 bucket, knowledge base and S3 connector, guardrail, IAM roles, log group
  and budget alert.
- Terraform state and variable files stay out of git (the repo is public and state holds the account id).
- `terraform destroy` removes everything.

# Phase 2
Build the best practice for the same flow as this custom RAG in AWS for both of the ingestion & retrieval

- Ingestion: upload the PDFs and metadata files, start the sync, wait for it and report failed files.
- Retrieval: `aws_agentic`, behind the existing `RAGPipeline` interface, so `ask` and the evals work
  without special cases.
- Serving: guardrails, cache, Lambda and logs.

# Phase 3
Run eval using the same data and approach to get the result for comparison with this custom RAG flow

- Answer scores, and the security samples against Guardrails. No recall@5, MRR or nDCG, for the same
  reason as our own agent: it searches several times, so there is no single top 5.
- Actual usage per question (searches, guardrail units), as input for the cost comparison.

# Phase 4
Update README.md with the ablation result along with the tech stack and approach used in AWS. Add cost comparison as well.

- The AWS setup in the results table, the stack table above, and what we learned.
- Monthly cost at 1,000, 10,000 and 100,000 questions, for AWS and for the custom flow (embeddings,
  electricity and a GPU machine), with every assumption stated.

# References
- [Managed knowledge bases](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-build-managed.html) and [regions](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-regions.html)
- [Query settings and filters](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-test-config.html)
- [AgenticRetrieveStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_AgenticRetrieveStream.html)
- [S3 metadata files](https://docs.aws.amazon.com/bedrock/latest/userguide/s3-data-source-connector.html)
- [Guardrail tiers](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-tiers.html)
- [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
- Terraform: [knowledge base](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/bedrockagent_knowledge_base), [data source](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/bedrockagent_data_source)
