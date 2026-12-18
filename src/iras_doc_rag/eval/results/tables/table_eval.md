# Table extraction: PyPDF vs Docling

Reference tables: `table_samples.yaml` (6 tables). PyPDF has no table structure, so only cell recall and row accuracy apply to it.

| table | pages | parser | cell_precision | cell_recall | cell_f1 | row_accuracy | teds |
|---|---|---|---|---|---|---|---|
| t1 | 58, 59, 60, 61, 62, 63 | pypdf | - | 0.98 | - | 0.52 | - |
| t1 | 58, 59, 60, 61, 62, 63 | docling | 0.92 | 0.92 | 0.92 | 0.81 | 0.92 |
| t2a | 43 | pypdf | - | 1.00 | - | 0.92 | - |
| t2a | 43 | docling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| t2b | 43 | pypdf | - | 1.00 | - | 0.88 | - |
| t2b | 43 | docling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| t3 | 16 | pypdf | - | 1.00 | - | 1.00 | - |
| t3 | 16 | docling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| t4 | 15, 16 | pypdf | - | 0.92 | - | 0.50 | - |
| t4 | 15, 16 | docling | 0.83 | 0.83 | 0.83 | 0.50 | 0.76 |
| t5 | 34, 35 | pypdf | - | 1.00 | - | 1.00 | - |
| t5 | 34, 35 | docling | 0.93 | 0.97 | 0.95 | 0.90 | 0.90 |

**Average**

| parser | cell_precision | cell_recall | cell_f1 | row_accuracy | teds |
|---|---|---|---|---|---|
| pypdf | - | 0.98 | - | 0.80 | - |
| docling | 0.95 | 0.95 | 0.95 | 0.87 | 0.93 |
