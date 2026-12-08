# Retrieval

(questions marked wrong in `review.jsonl` are left out; a passage counts when it is of
the question's document and holds the answer. `read`: what the assistant reads, 4 passages of 800 characters, so hit@6 and hit@20 there are hit@4)

| search | n | hit@1 | hit@3 | hit@6 | hit@20 | MRR |
|---|---|---|---|---|---|---|
| vector (en) | 149 | 66% | 83% | 89% | 95% | 0.75 |
| vector (ar) | 148 | 50% | 69% | 74% | 82% | 0.60 |
| text (en) | 149 | 65% | 82% | 93% | 96% | 0.75 |
| text (ar) | 148 | 6% | 8% | 11% | 20% | 0.08 |
| hybrid (en) | 149 | 68% | 89% | 95% | 99% | 0.79 |
| hybrid (ar) | 148 | 45% | 61% | 70% | 82% | 0.54 |
| hybrid_with_english_query (ar) | 148 | 66% | 86% | 91% | 99% | 0.77 |
| hybrid_on_drug_page (en) | 60 | 68% | 92% | 98% | 100% | 0.81 |
| hybrid_on_drug_page (ar) | 59 | 47% | 71% | 86% | 97% | 0.63 |
| read_before (en) | 149 | 68% | 89% | 91% | 91% | 0.78 |
| read_before (ar) | 148 | 66% | 85% | 89% | 89% | 0.75 |
| read_without_reranker (en) | 149 | 68% | 89% | 92% | 92% | 0.78 |
| read_without_reranker (ar) | 148 | 66% | 86% | 89% | 89% | 0.76 |
| read (en) | 149 | 76% | 93% | 94% | 94% | 0.84 |
| read (ar) | 148 | 75% | 93% | 95% | 95% | 0.84 |

## hybrid by list

| list | n | hit@1 | hit@3 | hit@6 | hit@20 | MRR |
|---|---|---|---|---|---|---|
| dhpc (ar) | 20 | 45% | 65% | 80% | 90% | 0.58 |
| dhpc (en) | 20 | 55% | 90% | 95% | 100% | 0.72 |
| drugs-circulars (ar) | 15 | 53% | 67% | 73% | 80% | 0.62 |
| drugs-circulars (en) | 15 | 93% | 100% | 100% | 100% | 0.97 |
| rmm (ar) | 15 | 53% | 60% | 60% | 67% | 0.57 |
| rmm (en) | 15 | 73% | 93% | 93% | 93% | 0.82 |
| safety-alert (ar) | 25 | 28% | 44% | 48% | 64% | 0.35 |
| safety-alert (en) | 25 | 60% | 76% | 92% | 96% | 0.69 |
| safety-labeling (ar) | 14 | 86% | 93% | 93% | 100% | 0.89 |
| safety-labeling (en) | 14 | 86% | 100% | 100% | 100% | 0.92 |
| us-labels (ar) | 59 | 39% | 59% | 73% | 88% | 0.50 |
| us-labels (en) | 60 | 65% | 87% | 95% | 100% | 0.77 |

## read by list

| list | n | hit@1 | hit@3 | hit@6 | hit@20 | MRR |
|---|---|---|---|---|---|---|
| dhpc (ar) | 20 | 45% | 80% | 90% | 90% | 0.62 |
| dhpc (en) | 20 | 45% | 80% | 90% | 90% | 0.62 |
| drugs-circulars (ar) | 15 | 100% | 100% | 100% | 100% | 1.00 |
| drugs-circulars (en) | 15 | 100% | 100% | 100% | 100% | 1.00 |
| rmm (ar) | 15 | 73% | 93% | 93% | 93% | 0.82 |
| rmm (en) | 15 | 87% | 93% | 93% | 93% | 0.90 |
| safety-alert (ar) | 25 | 60% | 88% | 88% | 88% | 0.73 |
| safety-alert (en) | 25 | 60% | 88% | 88% | 88% | 0.73 |
| safety-labeling (ar) | 14 | 93% | 100% | 100% | 100% | 0.96 |
| safety-labeling (en) | 14 | 93% | 100% | 100% | 100% | 0.96 |
| us-labels (ar) | 59 | 81% | 95% | 97% | 97% | 0.88 |
| us-labels (en) | 60 | 80% | 95% | 95% | 95% | 0.87 |
