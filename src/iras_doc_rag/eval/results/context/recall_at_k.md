# Recall@k with and without contextual chunks

Same parser, chunker and embeddings; only the LLM-written chunk context differs.

| index | group | mode | recall@1 | recall@3 | recall@5 | recall@10 | recall@20 |
|---|---|---|---|---|---|---|---|
| docling | overall | strict | 0.42 | 0.67 | 0.79 | 0.92 | 0.92 |
| docling | overall | lenient | 0.42 | 0.67 | 0.83 | 0.92 | 0.92 |
| docling | multi_hop | strict | 0.00 | 0.00 | 0.25 | 0.50 | 0.50 |
| docling | multi_hop | lenient | 0.00 | 0.00 | 0.50 | 0.50 | 0.50 |
| docling | pronoun | strict | 0.00 | 0.50 | 0.50 | 1.00 | 1.00 |
| docling | pronoun | lenient | 0.00 | 0.50 | 0.50 | 1.00 | 1.00 |
| docling | simple | strict | 0.80 | 1.00 | 1.00 | 1.00 | 1.00 |
| docling | simple | lenient | 0.80 | 1.00 | 1.00 | 1.00 | 1.00 |
| docling | table | strict | 0.33 | 0.67 | 1.00 | 1.00 | 1.00 |
| docling | table | lenient | 0.33 | 0.67 | 1.00 | 1.00 | 1.00 |
| docling_context | overall | strict | 0.54 | 0.71 | 0.88 | 0.92 | 0.92 |
| docling_context | overall | lenient | 0.54 | 0.75 | 0.92 | 0.92 | 0.92 |
| docling_context | multi_hop | strict | 0.25 | 0.25 | 0.25 | 0.50 | 0.50 |
| docling_context | multi_hop | lenient | 0.25 | 0.50 | 0.50 | 0.50 | 0.50 |
| docling_context | pronoun | strict | 0.50 | 0.50 | 1.00 | 1.00 | 1.00 |
| docling_context | pronoun | lenient | 0.50 | 0.50 | 1.00 | 1.00 | 1.00 |
| docling_context | simple | strict | 0.80 | 1.00 | 1.00 | 1.00 | 1.00 |
| docling_context | simple | lenient | 0.80 | 1.00 | 1.00 | 1.00 | 1.00 |
| docling_context | table | strict | 0.33 | 0.67 | 1.00 | 1.00 | 1.00 |
| docling_context | table | lenient | 0.33 | 0.67 | 1.00 | 1.00 | 1.00 |
