# Instructions

Create an RAG pipeline (ingestion, retrieval and eval at both ingestion and retrieval) for IRAS documents described in 'data/sources.yaml' and download to 'data/raw/'. This is a python repo setup with uv.

# Ingestion Pipeline
1. Parsing: use Docling
    a. Convert the PDFs to Markdown/JSON, keeping headings, tables and page numbers.
    b. Store metadata on every chunk: source id, guide title, edition, publication date, tax type, is_latest (all from 'data/sources.yaml'), section path, page.
    c. Show a before-and-after: plain PyPDF text versus Docling's output on a table page.
2. Chunking and contextual retrieval
    a. Use hierarchy-aware chunks (Docling's HybridChunker), with tables kept whole.
    b. At indexing time, LLM writes context for each chunk
    c. Keep the original text in metadata so answers can cite it exactly
3. Store data in Vector DB: ParadeDB image (pgvector + pg_search BM25)

# Retrieval Pipeline
1. Vector DB and hybrid search
    a. Dense embeddings plus BM25 (use the ParadeDB Postgres image), fused with reciprocal rank fusion (RRF). 
    b. Metadata filters (example: latest version only)
2. Reranking 
    a. Retrieve the top 30 from hybrid search, then rerank down to 5 with BGE-reranker-v2-m3 (self-hosted).
3. Agentic RAG: LangGraph
    a. *Router*: decides whether to answer directly, retrieve, or ask the user to clarify.
    b. *Query rewriting and decomposition*: splits multi-part questions into sub-questions, e.g. "InvoiceNow deadline" + "who must register".
    c. *Retrieve*: hybrid search, then rerank.
    d. *Grade documents*: if nothing relevant comes back, rewrite the query and retry, with a retry limit (corrective RAG).
    e. *Generate*: answer with citations (guide, section, page).
    f. *Check grounding*: if the answer isn't supported by the retrieved chunks, regenerate or say "not found in the guides".    

# Serving
Build a FastAPI with input sanitizer, PII masking, respose cache, JSON logging, metrics and LangSmith tracing

# Evaluation
*Golden set*: 10-15 synthetic questions with the expected answer and source(s). Mix them:
    a. simple lookups
    b. table questions
    c. multi-hop questions spanning two guides
    d. questions using pronouns or "this scheme"
    e. out-of-scope questions, where the right answer is "not in the guides"
*Golden set labelling* (must work for every pipeline setup, including the PyPDF baseline):
    a. Label each source as: guide, page, section, and a short quote copied from the PDF.
       Never label with chunk IDs, because each parser/chunker produces different chunks.
    b. Keep each quote short (one sentence or one table row) so it fits inside a single chunk.
    c. Multi-hop questions list two or more sources. Out-of-scope questions list none.
    d. Store the golden set in 'src/iras_doc_rag/eval/golden_set.yaml'.
*Mapping labels to chunk IDs* (done by the eval script on each run):
    a. Chunk IDs are a stable hash of the chunk's source text (excluding any LLM-written context),
       so they stay the same while the parser and chunker are unchanged.
    b. For each run, find the chunk(s) that contain each quote (ignoring whitespace,
       allowing near-matches) and use those chunk IDs as the relevant set.
    c. Save the quote-to-chunk mapping per run in 'src/iras_doc_rag/eval/results/' so it can be checked by hand.
    d. Report two scores: strict (the chunk contains the quote) and lenient (the chunk is from the same guide and page).
       The lenient score shows whether a PyPDF miss is real or caused by scrambled table text.
    e. Out-of-scope questions are excluded from retrieval metrics and scored only on the answer.
*Loading eval*: 
    a. Table extraction accuracy on 5 sampled tables. The sample will be given under the 'src/iras_doc_rag/eval/' foler.
    b. Recall@k with and without contextual chunks.
*Retrieval eval*: recall@5, MRR and nDCG.
*Answer eval*: RAGAS (faithfulness, answer relevancy, context precision and recall), plus citation correctness (the guide and page cited in the answer match the golden-set sources). Run it in LangSmith as an experiment.

# Phases
Work this project in phases, in each phase create a tickable task that when working on the project and task, mark the task to show that it is completed. Create the plan in PLAN.md, and stop after each phase for review.
Build the project in the following phases:
1. Baseline RAG and the golden set (build the eval first). PyPDF + recursive chunks + dense-only pgvector + no reranker. Build the sample document download script 'scripts/download_sources.py'. ParadeDB container with dense-only search.
2. Docling parsing, then contextual chunks.
3. BM25 + RRF hybrid search, then the BGE reranker
4. The LangGraph agentic flow.
5. FastAPI, security middleware, LangSmith tracing.
6. The ablation runs, README, architecture diagram

# Tech Stacks
use local ollama qwen3.5:9b-q4_K_M as the LLM. For RAGAS, use local LLM ollama gemma4:26b.

# Commands
- Setup: `uv sync`, copy `.env.example` to `.env` and fill in keys, then `docker compose up -d`
- Download guides: `uv run iras-doc-rag download` (or `uv run python scripts/download_sources.py`)
- Ingest: `uv run iras-doc-rag ingest --config configs/baseline.yaml`
- Ask: `uv run iras-doc-rag ask "question" --config configs/baseline.yaml`
- Evals: `uv run python scripts/eval.py retrieval|answers|all --config configs/baseline.yaml`
- Tests and lint (must pass before a phase is done): `uv run pytest` and `uv run ruff check src tests scripts`

# Rules
1. Build a swapable pipeline framework, has a config file to swap parser (docling, llamaparse), chunking strategy (recursive, parent-child, etc), contextual retrieval, db swap (supabase or qdrant, etc), reranking (cohere, bge, none, etc), etc. Just build interfaces aligned with the contract, no need to list the options for the swapable components.
2. Use text-embedding-3-small at 1536 embedding model
3. Build a docker and startup the required services (ParadeDB for pgvector + pg_search BM25, bge reranker, fastapi, etc)
4. No secrets stored in code
5. Build code that is human readable and easy to maintain. Add comments on how things work when necessary.
6. Data folder is git ignored. Under data folder create subfolders: raw, parsed, chunks, cache, pgvector_storage
7. Build .env.example for the secrets (OpenAI, Langsmith key, cohere api key)

# Deliverables
1. README.md with the architecture diagram, ablation table and lessons learned.
2. subfolder under source root 'src/iras_doc_rag': 'ingest/' (Docling, contextualizer, indexer), 'retrieval/', 'agent/' (LangGraph), 'api/', 'eval/' (golden set, scripts, results).
3. 'scripts/' with 'download_sources.py' (downloads the guides in 'data/sources.yaml' to 'data/raw/') and command-line entry points for ingest, eval and ablation runs.
4. docker-compose.yml (all the required services. For example: API + PGVector, etc).