# Before and after: `gst_invoicenow_requirement`, PDF page 43

PyPDF returns the page as plain text: cells that wrap over several lines are
interleaved, and nothing marks where a row or column starts. Docling detects the
tables and rebuilds them as cell grids (shown here as Markdown tables).

## Table scores on this page

| table | parser | cell_precision | cell_recall | cell_f1 | row_accuracy | teds |
|---|---|---|---|---|---|---|
| t2a | pypdf | - | 1.00 | - | 0.92 | - |
| t2a | docling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| t2b | pypdf | - | 1.00 | - | 0.88 | - |
| t2b | docling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

## Before: PyPDF

```text
Adopting GST InvoiceNow Requirement for GST-registered Businesses 
 
41 
 
 
Example 24 (continued) 
At the line-item level (continued) 
Relevant 
Business 
Terms 
Name of MDE Peppol invoice (Type 1A 
submission) or Solution-extracted 
invoice (Type 2 submission) 
For the shoes 
IBT-126 Invoice Line Identifier 3 
IBT-129 Quantity 10 
IBT-130 Unit PC 
IBT-131 
Invoice Line Net Amount 400.00 
Currency ID for Invoice Line Net 
Amount 
SGD 
IBT-153 Item Name Shoes 
IBT-151 Item GST Category Code  ZR 
IBT-152 Item GST Category Rate  0 
IBT-167 Item GST Category Tax Scheme 
ID 
GST 
IBT-146 Item Net Price 40.00 
 
At the subtotal level 
Relevant 
Business 
Terms 
Name of MDE Peppol invoice (Type 1A 
submission) or Solution-extracted 
invoice (Type 2 submission) 
For all standard-rated supplies 
IBT-116 
Subtotal GST Category Taxable 
Amount 300.00  
Currency ID for Subtotal GST 
Category Taxable Amount SGD 
IBT-117 
Subtotal GST Category Tax 
Amount 27.00  
Currency ID for Subtotal GST 
Category Tax Amount SGD 
IBT-118 Subtotal GST Category Code  SR 
IBT-118-1 Subtotal GST Category Tax Scheme ID GST 
IBT-119 Subtotal GST Category Rate  9 
For all zero-rated supplies 
IBT-116 Subtotal GST Category Taxable Amount 400.00  
 Currency ID for Subtotal GST Category Taxable Amount SGD 
IBT-117 Subtotal GST Category Tax Amount 0.00  
 Currency ID for Subtotal GST Category Tax Amount SGD 
IBT-118 Subtotal GST Category Code  ZR 
IBT-118-1 Subtotal GST Category Tax Scheme ID GST 
IBT-119 Subtotal GST Category Rate  0
```

## After: Docling

## Example 24 (continued)

## At the line-item level (continued)

| Relevant Business Terms   | Name of MDE                             | Peppol invoice (Type 1A submission) or Solution-extracted invoice (Type 2 submission)   |
|---------------------------|-----------------------------------------|-----------------------------------------------------------------------------------------|
| For the shoes             | For the shoes                           | For the shoes                                                                           |
| IBT-126                   | Invoice Line Identifier                 | 3                                                                                       |
| IBT-129                   | Quantity                                | 10                                                                                      |
| IBT-130                   | Unit                                    | PC                                                                                      |
| IBT-131                   | Invoice Line Net Amount                 | 400.00                                                                                  |
| IBT-131                   | Currency ID for Invoice Line Net Amount | SGD                                                                                     |
| IBT-153                   | Item Name                               | Shoes                                                                                   |
| IBT-151                   | Item GST Category Code                  | ZR                                                                                      |
| IBT-152                   | Item GST Category Rate                  | 0                                                                                       |
| IBT-167                   | Item GST Category Tax Scheme ID         | GST                                                                                     |
| IBT-146                   | Item Net Price                          | 40.00                                                                                   |

## At the subtotal level

| Relevant Business Terms         | Name of MDE                                          | Peppol invoice (Type 1A submission) or Solution-extracted invoice (Type 2 submission)   |
|---------------------------------|------------------------------------------------------|-----------------------------------------------------------------------------------------|
| For all standard-rated supplies | For all standard-rated supplies                      | For all standard-rated supplies                                                         |
| IBT-116                         | Subtotal GST Category Taxable Amount                 | 300.00                                                                                  |
| IBT-116                         | Currency ID for Subtotal GST Category Taxable Amount | SGD                                                                                     |
| IBT-117                         | Subtotal GST Category Tax Amount                     | 27.00                                                                                   |
| IBT-117                         | Currency ID for Subtotal GST Category Tax Amount     | SGD                                                                                     |
| IBT-118                         | Subtotal GST Category Code                           | SR                                                                                      |
| IBT-118-1                       | Subtotal GST Category Tax Scheme ID                  | GST                                                                                     |
| IBT-119                         | Subtotal GST Category Rate                           | 9                                                                                       |
| For all zero-rated supplies     | For all zero-rated supplies                          | For all zero-rated supplies                                                             |
| IBT-116                         | Subtotal GST Category Taxable Amount                 | 400.00                                                                                  |
|                                 | Currency ID for Subtotal GST Category Taxable Amount | SGD                                                                                     |
| IBT-117                         | Subtotal GST Category Tax Amount                     | 0.00                                                                                    |
|                                 | Currency ID for Subtotal GST Category Tax Amount     | SGD                                                                                     |
| IBT-118                         | Subtotal GST Category Code                           | ZR                                                                                      |
| IBT-118-1                       | Subtotal GST Category Tax Scheme ID                  | GST                                                                                     |
| IBT-119                         | Subtotal GST Category Rate                           | 0                                                                                       |
