# Ablation

Built by `uv run python scripts/ablation.py` from the saved eval results.
Strict scores; 12 in-scope questions (scope: all 14). One question moves a score by
up to 0.08, so differences of that size are not evidence on their own.

## Retrieval

| config | what changes | recall@5 | MRR | nDCG@5 |
| --- | --- | --- | --- | --- |
| baseline | PyPDF, recursive chunks, dense search | 0.75 | 0.54 | 0.57 |
| docling | + Docling and hierarchy-aware chunks | 0.79 | 0.57 | 0.62 |
| docling_context | + LLM-written context per chunk | 0.88 | 0.70 | 0.72 |
| hybrid | + BM25, fused with RRF | 0.88 | 0.69 | 0.74 |
| hybrid_rerank | + BGE reranker (replaces the order) | 0.83 | 0.72 | 0.74 |
| hybrid_rerank_fused | + reranker fused with the search order | 0.92 | 0.70 | 0.74 |

## Answers (RAGAS judge: local gemma4:e4b)

| config | what changes | faithful. | ans. rel. | ctx prec. | ctx recall | cite P | cite R | source recall | scope | s/question |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | PyPDF, recursive chunks, dense search | 0.97 | 0.65 | 0.51 | 0.88 | 0.60 | 0.71 | 0.75 | 0.93 | - |
| docling | + Docling and hierarchy-aware chunks | 0.88 | 0.72 | 0.55 | 0.88 | 0.65 | 0.79 | 0.79 | 0.93 | - |
| docling_context | + LLM-written context per chunk | 0.98 | 0.81 | 0.68 | 0.96 | 0.58 | 0.79 | 0.88 | 1.00 | - |
| hybrid | + BM25, fused with RRF | 0.96 | 0.75 | 0.71 | 0.93 | 0.75 | 0.88 | 0.88 | 1.00 | - |
| hybrid_rerank | + BGE reranker (replaces the order) | 0.96 | 0.73 | 0.67 | 0.79 | 0.64 | 0.83 | 0.83 | 1.00 | - |
| hybrid_rerank_fused | + reranker fused with the search order | 1.00 | 0.81 | 0.72 | 0.96 | 0.77 | 0.92 | 0.92 | 1.00 | 3.9 |
| agent_no_rerank | `hybrid` + agent | 0.99 | 0.79 | 0.76 | 0.97 | 0.74 | 0.88 | 0.88 | 1.00 | 14.3 |
| agent | `hybrid_rerank` + agent | 0.96 | 0.77 | 0.70 | 0.92 | 0.69 | 0.88 | 0.88 | 1.00 | 15.4 |
| agent_rerank_fused | `hybrid_rerank_fused` + agent | 0.95 | 0.79 | 0.72 | 1.00 | 0.75 | 0.96 | 0.96 | 1.00 | 13.7 |
| aws_agentic | everything on AWS (Bedrock) | 0.96 | 0.82 | 0.64 | 0.97 | 0.85 | 0.96 | 0.88 | 1.00 | 4.2 |
| azure_agentic | everything on Azure (AI Search) | 0.92 | 0.66 | 0.74 | 1.00 | 0.76 | 0.88 | 1.00 | 0.93 | 10.1 |
| azure_fixes | `azure_agentic` + our fixes | 0.89 | 0.66 | 0.82 | 1.00 | 0.81 | 0.88 | 1.00 | 0.93 | 12.0 |

Source recall = share of the labelled quotes in the chunks the LLM saw. For configs
without the agent that is the strict recall@5.

## Change per step

| step | compared to | cite P | cite R | source recall |
| --- | --- | --- | --- | --- |
| docling | baseline | +0.05 | +0.08 | +0.04 |
| docling_context | docling | -0.07 | +0.00 | +0.08 |
| hybrid | docling_context | +0.17 | +0.08 | +0.00 |
| hybrid_rerank | hybrid | -0.11 | -0.04 | -0.04 |
| hybrid_rerank_fused | hybrid_rerank | +0.13 | +0.08 | +0.08 |
| agent_no_rerank | hybrid | -0.01 | +0.00 | +0.00 |
| agent | hybrid_rerank | +0.06 | +0.04 | +0.04 |
| agent_rerank_fused | hybrid_rerank_fused | -0.02 | +0.04 | +0.04 |
| aws_agentic | agent_rerank_fused | +0.10 | +0.00 | -0.08 |
| azure_agentic | agent_rerank_fused | +0.01 | -0.08 | +0.04 |
| azure_fixes | azure_agentic | +0.04 | +0.00 | +0.00 |
