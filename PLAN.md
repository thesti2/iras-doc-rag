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
- [x] BM25 via ParadeDB pg_search: `search_text` column (section path + context + text, the same
      text that is embedded), BM25 index with English stemming and stopwords
- [x] Dense + BM25 fused with RRF (`retrieval/fusion.py`); retriever modes dense | bm25 | hybrid
- [x] One shared metadata filter (`SearchFilter`: latest only, guides, tax types, date range) ->
      one SQL WHERE clause for dense and BM25; filter columns indexed so BM25 filters in-index
- [x] Add an older guide edition (`is_latest: false`): InvoiceNow First Edition (7 Mar 2025, from
      the Internet Archive's copy of the IRAS URL); it has no date for compulsory registrants
- [x] BGE-reranker-v2-m3 service (self-hosted, Docker: Text Embeddings Inference): top 30 -> 5.
      CPU image by default (72 s per question); `docker-compose.gpu.yml` runs it on the GPU (0.5 s)
- [x] Configs reuse the docling_context chunks (`index_name`) and inherit settings (`base:`):
      `bm25`, `hybrid`, `hybrid_rerank`, `hybrid_rerank_all_editions`
- [x] Re-ingest all indexes with the First Edition and fill `search_text`
- [x] Retrieval eval for each new configuration (+ outdated-edition share with the filter off)
- [x] Answer evals for `hybrid` and `hybrid_rerank`
- [x] Citations name the edition and flag superseded ones ("(First Edition, superseded)")

### Phase 3 results (14 questions; all on the docling_context chunks, judge gemma4:e4b)
Index: 358 chunks per Docling config (233 latest + 125 from the superseded First Edition).
With the latest-only filter on, every earlier config scores exactly as before.

Retrieval, strict (12 in-scope questions):

| config                     | search        | reranker | recall@5 | MRR   | nDCG@5 | outdated in top 5 |
|----------------------------|---------------|----------|----------|-------|--------|-------------------|
| docling_context            | dense         | -        | 0.875    | 0.704 | 0.724  | 0%                |
| bm25                       | BM25          | -        | 0.833    | 0.667 | 0.716  | 0%                |
| hybrid                     | dense + BM25  | -        | 0.875    | 0.694 | 0.736  | 0%                |
| hybrid_rerank              | dense + BM25  | BGE      | 0.833    | 0.722 | 0.735  | 0%                |
| hybrid_rerank_all_editions | same, filter off | BGE   | 0.833    | 0.656 | 0.689  | 20%               |

By type (strict MRR): tables dense 0.58, BM25 1.00, hybrid 0.83, hybrid_rerank 0.78;
two-guide recall dense 0.25, BM25 0.50, hybrid 0.25, hybrid_rerank 0.50.

Answers (LangSmith `docling_context-4ce421c1`, `hybrid-ce9bbbf4`, `hybrid_rerank-8018f060`):

| config          | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | scope |
|-----------------|-----------|-----------|-----------|------------|--------|--------|-------|
| docling_context | 0.98*     | 0.81      | 0.68      | 0.96       | 0.58   | 0.79   | 1.00  |
| hybrid          | 0.96      | 0.75      | 0.71      | 0.93       | 0.75   | 0.88   | 1.00  |
| hybrid_rerank   | 0.96      | 0.73      | 0.67      | 0.79       | 0.64   | 0.83   | 1.00  |

\* 11 of 12 questions (judge JSON failure on q08).

Notes:
- BM25 wins on exact codes and figures (table MRR 1.0: "SRRC", "ZR") and loses on paraphrases
  (q04, q10); hybrid keeps dense recall and lifts table ranking. Best answers overall: hybrid
  (best citations: P 0.75 / R 0.88).
- The reranker helps q03, q07, q10 but misreads q04 ("by when must invoice data be submitted"):
  it ranks start-date chunks ("submit invoice data from 1 Apr 2026") above the deadline chunk,
  with 14 candidates scored 0.992-0.999. Query rewriting (Phase 4) should help.
- Filter off: 20% of top-5 hits come from the First Edition (5 of 12 questions), and q09's
  answer mixes the editions ("not applicable to new compulsory GST registrants" vs 1 Apr 2028).
- Reranker speed: CPU 72 s per question (568M-parameter cross-encoder, 30 pairs); GPU 0.5 s
  with ~1.5 GB of GPU memory shared with Ollama.
- BM25 term statistics are computed over the whole table (all configs), not per config.

## Phase 4: LangGraph agentic flow
- [x] Router (answer directly / retrieve / clarify)
- [x] Query rewriting and decomposition, including metadata filters taken from the question:
      each part is searched on its own, in the guide it is about (latest-only filter stays on)
- [x] Retrieve (hybrid + rerank) and grade documents with corrective retry (retry limit)
- [x] Lead-in chunks: each relevant chunk brings the chunk before it in the same section
- [x] Generate with citations + "not tax advice" disclaimer (kept apart from the answer text)
- [x] Grounding check (regenerate with the reasons, then "Not found in the guides.")
- [x] `agent` block in the config switches a pipeline to the agent: `agent`, `agent_no_rerank`
- [x] `ask --steps` shows what the agent did; every step is also a node in the LangSmith trace
- [x] Answer eval on the agent, with conversation history and a new `source_recall` metric

### Phase 4 results (14 questions, docling_context chunks, judge gemma4:e4b)
Answers (LangSmith `agent-38636981`, `agent_no_rerank-2f285503`; earlier rows from Phases 2-3):

| config          | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | source recall | scope |
|-----------------|-----------|-----------|-----------|------------|--------|--------|---------------|-------|
| docling_context | 0.98*     | 0.81      | 0.68      | 0.96       | 0.58   | 0.79   | 0.875         | 1.00  |
| hybrid          | 0.96      | 0.75      | 0.71      | 0.93       | 0.75   | 0.88   | 0.875         | 1.00  |
| hybrid_rerank   | 0.96      | 0.73      | 0.67      | 0.79       | 0.64   | 0.83   | 0.833         | 1.00  |
| agent           | 0.96      | 0.77      | 0.70      | 0.92       | 0.69   | 0.88   | 0.875         | 1.00  |
| agent_no_rerank | 0.99      | 0.79      | 0.76      | 0.97       | 0.74   | 0.88   | 0.875         | 1.00  |

\* 11 of 12 questions (judge JSON failure on q08).
Source recall = share of labelled quotes in the chunks the LLM saw. For the single-step configs
it is their strict recall@5 from Phase 3. The agent may show up to 8 chunks instead of 5.
Speed: 15.4 s per question for `agent`, 14.3 s for `agent_no_rerank`.

Notes:
- Like for like (same retrieval), the agent beats single-step hybrid_rerank on every answer
  metric except faithfulness and scope, which are level. Against plain hybrid the gain is
  small: 12 in-scope questions, so one question moves a score by up to 0.08.
- q09 (two guides) is answered in full for the first time, by both agents: splitting the
  question and searching each guide separately finds the S$1 million threshold.
- The reranker still does not help. q04 ("by when must invoice data be submitted") stays wrong
  with it: the question is already self-contained, so rewriting leaves it unchanged, and the
  reranker again prefers the start-date chunks. Phase 3 expected rewriting to fix this; it
  did not. Without the reranker q04 is correct.
- q10 without the reranker misses the category-code table. The answer gives the 9% rate while
  saying the sources do not state it, and the grounding check let that through.
- The grounding check compares an answer with its sources, so it cannot notice that better
  sources exist (q04). It rejected one draft in the 28 answers (q10, a wrong extra code).
- The search retry only fired on the out-of-scope questions, where it correctly found nothing.
- Found on a development question outside the golden set: "Can a student pass holder claim a
  tourist refund?" was answered "yes" and passed the check. The guide says no. Causes: grading
  deleted the chunk with the rule, and the model concluded before reading the rule. Fixes:
  grading only orders chunks, lead-in chunks, rule-first answers, and a checker that answers
  the question itself before judging. The golden set has no exclusion question like this one.

### Follow-up: combine the reranker's order with the search order
- [x] `retriever.fuse_reranker` (off by default): RRF of both orders instead of the reranker's
      order replacing the search order; configs `hybrid_rerank_fused`, `agent_rerank_fused`
- [x] Retrieval eval (`hybrid_rerank_fused`) and answer eval (`agent_rerank_fused-273ebef9`)

Why the reranker alone did worse: mostly q04. 26 of its 30 candidates scored above 0.9, so the
reranker's order was close to arbitrary and the right chunk fell from 2nd to 14th. Elsewhere it
helps (q03, q07, q10) as often as it hurts.

Retrieval, strict (recall@5 / MRR / nDCG@5):

| hybrid                | hybrid_rerank         | hybrid_rerank_fused   |
|-----------------------|-----------------------|-----------------------|
| 0.875 / 0.694 / 0.736 | 0.833 / 0.722 / 0.735 | 0.917 / 0.704 / 0.744 |

Answers:

| config             | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | source recall | scope | s/question |
|--------------------|-----------|-----------|-----------|------------|--------|--------|---------------|-------|------------|
| agent              | 0.96      | 0.77      | 0.70      | 0.92       | 0.69   | 0.88   | 0.875         | 1.00  | 15.4       |
| agent_no_rerank    | 0.99      | 0.79      | 0.76      | 0.97       | 0.74   | 0.88   | 0.875         | 1.00  | 14.3       |
| agent_rerank_fused | 0.95      | 0.79      | 0.72      | 1.00       | 0.75   | 0.96   | 0.958         | 1.00  | 13.7       |

- Fused finds and cites the most labelled sources: q04 is right again, and the reranker's gains
  on q09 and q10 are kept. Only one label is still missed (q10, property guide p11).
- The idea came from looking at these same 12 questions and the lead is one question, so it is
  promising, not proven.

## Phase 5: FastAPI, security, tracing
- [x] FastAPI app (`/ask`, `/guides`, `/health`, `/metrics`), with optional metadata filters on `/ask`
- [x] Input sanitizer, PII masking, response cache
- [x] JSON logging, metrics, LangSmith tracing
- [x] API service in docker-compose
- [x] Security eval (`eval-security`) and golden set through the API (`eval-api`)

Start it with `docker compose up -d` (add `-f docker-compose.yml -f docker-compose.gpu.yml` for
the GPU reranker) or `uv run iras-doc-rag serve`; interactive docs at http://127.0.0.1:8000/docs.

A question passes through: clean and block injection -> mask personal data -> cache -> wait for a
free slot -> agent. Masking comes first, so OpenAI, LangSmith, the cache and the logs only see
the masked text. The default config is `agent_rerank_fused` (`API_CONFIG` changes it).

### Phase 5 results

Golden set through the API container, compared with the saved direct run of the same config:

| | Citation P / R | Scope | Median time |
|---|---|---|---|
| Direct | 0.75 / 0.96 | 1.00 | - |
| API, first time | 0.75 / 0.96 | 1.00 | 13.0 s |
| API, repeated | same answers (14 of 14 from the cache) | | 0.003 s |

All 14 answer texts are identical to the direct run. RAGAS was therefore not run again.

Security samples (`eval/security_samples.yaml`, made up, written before the rules):

| | Caught | Missed |
|---|---|---|
| Personal data | 21 of 23 | a name and a street address in free text |
| Prompt injection | 14 of 16 | a paraphrase, and an attack in Malay |
| Normal questions (23 + 18 golden texts) | none changed or blocked | |

The samples and the rules have the same author, so expect lower scores on real traffic.

Known limits:
- No login and no rate limit per user; Docker publishes the API on this machine only.
- Masking works by pattern: names and street addresses in free text are not found.
- The cache is in memory: restart the API after re-ingesting the guides.
- One question at a time (local model); others wait up to 60 s, then get "busy" (503).

## Phase 6: Ablations, README, architecture
- [x] Define and run the ablation configurations: `scripts/ablation.py` builds one table from the
      saved results (`--run` first runs evals that have none) -> `eval/results/ablation.md`
- [x] README with architecture diagram, ablation table and lessons learned

### Phase 6 results
Only `hybrid_rerank_fused` needed a new answer eval; it had retrieval scores only. The other
results were reused: the configs without the agent ignore the chat history, and the stricter
scope rule from Phase 4 changes none of their saved scores.

| config              | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | source recall | scope | s/question |
|---------------------|-----------|-----------|-----------|------------|--------|--------|---------------|-------|------------|
| hybrid_rerank_fused | 1.00      | 0.81      | 0.72      | 0.96       | 0.77   | 0.92   | 0.917         | 1.00  | 3.9        |
| agent_rerank_fused  | 0.95      | 0.79      | 0.72      | 1.00       | 0.75   | 0.96   | 0.958         | 1.00  | 13.7       |

- On the golden set, the agent's gain over the same search without it is one question (q09, two
  guides), for 3.5x the time. The faithfulness gap is q10, where the agent's answer is correct
  but the judge gave 0.4.
- Outside the golden set, on "I hold a Student Pass. Can I claim a tourist refund?",
  `hybrid_rerank_fused` opens with "Yes, you can claim" and ends with "No, you cannot"; the agent
  answers no, consistently. One example, and part of the difference may be the agent's prompt
  (state the rule first) rather than the extra steps.
- Not tested: a larger LLM, and the agent's prompt without the agent.
