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
      (judge later changed to gemma4:e4b, see Phase 2)

### Baseline results (14 questions; LangSmith experiment `baseline-f5ea17cd`)
Retrieval (12 in-scope questions):

| mode    | recall@5 | MRR   | nDCG@5 |
|---------|----------|-------|--------|
| strict  | 0.750    | 0.544 | 0.573  |
| lenient | 0.833    | 0.618 | 0.645  |

Answers (judge gemma4:26b): faithfulness 0.98, answer relevancy 0.61, context precision 0.67,
context recall 0.88, citation precision 0.69, citation recall 0.75, scope handling 0.93.
Re-judged with gemma4:e4b in Phase 2 (`baseline-6c44c498`); compare configs with those numbers.
Known misses: q02 (answer chunk not in top 5), q10 (model did not pick the SR code),
q12 (correct answer cites p.19; golden set labels only p.5).

## Phase 2: Docling parsing, then contextual chunks
- [x] Table samples for the loading eval: `src/iras_doc_rag/eval/table_samples.yaml` (6 tables, checked against the PDF text)
- [x] Install Docling; Docling parser saving Markdown + JSON to `data/parsed/docling/` (headings, tables, page numbers)
- [x] PyPDF vs Docling before-and-after on a table page (report in `src/iras_doc_rag/eval/results/`)
- [x] HybridChunker chunker: hierarchy-aware, tables kept whole, `section_path` and pages in chunk metadata
- [x] `configs/docling.yaml`; ingest and run the retrieval + answer evals against the baseline
- [x] Contextualizer: local LLM writes 1-2 sentences of context per chunk at index time, cached on disk;
      context is embedded with the chunk, original text kept for citing
      (measure speed and context-window fit on the small guide first)
- [x] `configs/docling_context.yaml`; ingest and evaluate
- [x] Loading eval: table extraction accuracy (cell precision/recall/F1 + TEDS), PyPDF vs Docling
- [x] Loading eval: recall@k with and without contextual chunks
- [ ] Optional: diagram descriptions with a vision model (e.g. the eTRS flow on the tourist guide p.5)
- [x] Per-model context window (`num_ctx`) for answers (8k) and the judge (16k), so they fit the GPU
- [x] RAGAS judge switched from gemma4:26b to gemma4:e4b (26b ran out of memory); all configs re-judged
- [x] Judge calls traced in LangSmith (`wrap_openai`), so the judge's claims and verdicts are visible
- [x] Heading levels from the guides' numbering (Docling marks every PDF heading level 1), so
      `section_path` is a real path, e.g. "11 Common GST Scenarios > ... > Example 24"
- [x] Docling version included in the parse-cache fingerprint (an upgrade re-converts)

### Phase 2 results (14 questions; same golden set, same judge gemma4:e4b)
Chunks: baseline 296 (PyPDF, recursive), Docling 233 (HybridChunker, tables whole).
Context writing: 232 chunks in ~31 min with qwen3.5:9b (whole guide in the prompt, prefix cache reused).

Retrieval, strict (12 in-scope questions):

| config          | recall@5 | MRR   | nDCG@5 |
|-----------------|----------|-------|--------|
| baseline        | 0.750    | 0.544 | 0.573  |
| docling         | 0.792    | 0.565 | 0.618  |
| docling_context | 0.875    | 0.704 | 0.724  |

Recall@k with and without context (strict, `results/context/recall_at_k.md`):

| config          | @1   | @3   | @5   | @10  | @20  |
|-----------------|------|------|------|------|------|
| docling         | 0.42 | 0.67 | 0.79 | 0.92 | 0.92 |
| docling_context | 0.54 | 0.71 | 0.88 | 0.92 | 0.92 |

All numbers are after the heading-level fix (full section paths are embedded with each chunk:
docling recall@5 0.708 -> 0.792, docling_context 0.833 -> 0.875, mainly q12 now found).

Answers (LangSmith experiments `baseline-6c44c498`, `docling-7f8a93d9`, `docling_context-4ce421c1`;
judge reply limit 4096 tokens, as RAGAS's default 1024 cut off verdicts on long answers):

| config          | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | scope |
|-----------------|-----------|-----------|-----------|------------|--------|--------|-------|
| baseline        | 0.97      | 0.65      | 0.51      | 0.88       | 0.60   | 0.71   | 0.93  |
| docling         | 0.88      | 0.72      | 0.55      | 0.88       | 0.65   | 0.79   | 0.93  |
| docling_context | 0.98*     | 0.81      | 0.68      | 0.96       | 0.58   | 0.79   | 1.00  |

\* 11 of 12 questions: the judge returned malformed JSON 4 times for q08 (gemma4:e4b limit).

Table extraction (6 tables, `results/tables/table_eval.md`): Docling cell F1 0.95, TEDS 0.93,
row accuracy 0.87; PyPDF keeps the text (cell recall 0.98) but no structure (row accuracy 0.80).

Notes:
- Docling's default chunk text writes tables as "column = value" sentences; chunks now use
  Markdown tables so table rows can be quoted and matched exactly.
- Context fixes the follow-up q11 ("this scheme" -> Tourist Refund Scheme, rank 1) but on q09
  InvoiceNow chunks crowd out the property-guide source (recall@20 0.96 -> 0.92); question
  splitting in Phase 4 targets this.
- q12 ("it" = a property from the conversation) was missed by every setup until full section
  paths were embedded; now found at rank 3-5. Resolving "it" properly is Phase 4 (rewriting).
- With context, q09 now misses both halves in the top 5 (InvoiceNow chunks fill it): Phase 4.
- The judge scores "not found" answers inconsistently on faithfulness (0 or 1); use scope
  handling and recall for those.
- Citation precision for docling_context dropped (0.74 -> 0.58) because qwen3.5:9b cites wrong
  marker numbers (q11: right answer from [1], cited [3]) and cites extra chunks (q04). The
  prompt numbering was checked and is correct; Phase 4's grounding check should catch these.

## Phase 3: Hybrid search, then reranker
- [ ] BM25 via ParadeDB pg_search
- [ ] Dense + BM25 fused with RRF
- [ ] One shared metadata filter (guides, tax types, date range, latest only) applied to both dense and BM25
- [ ] Add an older guide edition (`is_latest: false`) to show the latest-only filter working
- [ ] BGE-reranker-v2-m3 service (self-hosted, Docker): top 30 -> 5
- [ ] Retrieval eval for each new configuration

## Phase 4: LangGraph agentic flow
- [ ] Router (answer directly / retrieve / clarify)
- [ ] Query rewriting and decomposition, including metadata filters taken from the question (e.g. guide)
- [ ] Retrieve (hybrid + rerank) and grade documents with corrective retry (retry limit)
- [ ] Generate with citations + "not tax advice" disclaimer
- [ ] Grounding check (regenerate or "not found in the guides")
- [ ] Answer eval on the agent

## Phase 5: FastAPI, security, tracing
- [ ] FastAPI app (`/ask`, `/health`, `/metrics`), with optional metadata filters on `/ask`
- [ ] Input sanitizer, PII masking, response cache
- [ ] JSON logging, metrics, LangSmith tracing
- [ ] API service in docker-compose

## Phase 6: Ablations, README, architecture
- [ ] Define and run the ablation configurations
- [ ] README with architecture diagram, ablation table and lessons learned
