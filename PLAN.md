# PLAN

Project plan for the IRAS e-Tax Guide RAG pipeline. Requirements live in `CLAUDE.md`.
Tick a box (`[x]`) when a task is done. Work stops after each phase for review.

## Phase 1: Baseline RAG + golden set (eval first)
Baseline = PyPDF + recursive chunks + dense-only search (ParadeDB/pgvector) + no reranker.

- [x] Project skeleton: `src/iras_doc_rag/` package, dependencies in `pyproject.toml`, `.env.example`, settings loaded from env
- [x] Swappable pipeline framework: YAML pipeline config (`configs/baseline.yaml`) + component registry and interfaces (parser, chunker, embedder, vector store, reranker, LLM)
- [x] `scripts/download_sources.py`: download guides from `data/sources.yaml` to `data/raw/`, write `data/raw/manifest.json` (sha256, size, downloaded_at)
- [x] `docker-compose.yml` with ParadeDB (pgvector + pg_search), Docker-managed volume
- [x] PyPDF parser (page text + page numbers) and recursive chunker (chunks never cross a page)
- [x] Chunk model with full metadata from `sources.yaml` and stable chunk IDs (hash of source text)
- [x] OpenAI embeddings (`text-embedding-3-small`, 1536) with an on-disk cache in `data/cache/`
- [x] Indexer: parse -> chunk -> embed -> store; writes `data/parsed/` and `data/chunks/` for inspection
- [x] Dense-only retrieval with metadata filters (`is_latest`, `source_id`)
- [x] Baseline answer generation with citations (guide, page) and "not found in the guides" fallback
- [x] Golden set (10-15 questions, all 5 types) in `src/iras_doc_rag/eval/golden_set.yaml`, labelled with guide + page + section + quote
- [x] Label-to-chunk mapping (strict quote match, lenient page match), saved per run
- [x] Retrieval eval: recall@5, MRR, nDCG@5 (strict + lenient)
- [x] Answer eval: RAGAS (faithfulness, answer relevancy, context precision, context recall) + citation correctness, run as a LangSmith experiment
- [x] CLI entry points (`iras-doc-rag ingest | ask | eval-retrieval | eval-answers`) + unit tests
- [x] Run the baseline end to end and record the first results
- [x] Switch the LLMs to local Ollama (qwen3.5:9b answers, gemma4:26b RAGAS judge); two-stage answer eval

### Baseline results (14 questions; LangSmith experiment `baseline-f5ea17cd`)
Retrieval (12 in-scope questions):

| mode    | recall@5 | MRR   | nDCG@5 |
|---------|----------|-------|--------|
| strict  | 0.750    | 0.544 | 0.573  |
| lenient | 0.833    | 0.618 | 0.645  |

Answers: faithfulness 0.98, answer relevancy 0.61, context precision 0.67, context recall 0.88,
citation precision 0.69, citation recall 0.75, scope handling 0.93 (both out-of-scope correct).
Known misses: q02 (answer chunk not in top 5), q10 (model did not pick the SR code),
q12 (correct answer cites p.19; golden set labels only p.5).

## Phase 2: Docling parsing, then contextual chunks
- [ ] Docling parser (Markdown/JSON with headings, tables, page numbers)
- [ ] PyPDF vs Docling before-and-after on a table page
- [ ] HybridChunker (hierarchy-aware, tables kept whole), section paths in metadata
- [ ] Contextualizer: LLM writes context per chunk at index time (cached), original text kept
      (local qwen: needs a context window above the 33k-token InvoiceNow guide; check the run time)
- [ ] Loading eval: table extraction accuracy on the 5 sampled tables
- [ ] Loading eval: recall@k with and without contextual chunks

## Phase 3: Hybrid search, then reranker
- [ ] BM25 via ParadeDB pg_search
- [ ] Dense + BM25 fused with RRF
- [ ] BGE-reranker-v2-m3 service (self-hosted, Docker): top 30 -> 5
- [ ] Retrieval eval for each new configuration

## Phase 4: LangGraph agentic flow
- [ ] Router (answer directly / retrieve / clarify)
- [ ] Query rewriting and decomposition
- [ ] Retrieve (hybrid + rerank) and grade documents with corrective retry (retry limit)
- [ ] Generate with citations + "not tax advice" disclaimer
- [ ] Grounding check (regenerate or "not found in the guides")
- [ ] Answer eval on the agent

## Phase 5: FastAPI, security, tracing
- [ ] FastAPI app (`/ask`, `/health`, `/metrics`)
- [ ] Input sanitizer, PII masking, response cache
- [ ] JSON logging, metrics, LangSmith tracing
- [ ] API service in docker-compose

## Phase 6: Ablations, README, architecture
- [ ] Define and run the ablation configurations
- [ ] README with architecture diagram, ablation table and lessons learned
