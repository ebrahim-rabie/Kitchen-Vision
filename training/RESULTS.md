# Results Template

Record baseline and candidate results here. Do not replace this with a single pooled score. Rows for `person_ppe_region` are upserted by `py -m training.evaluate_model`; edit other rows manually.

| Model version | Task | Dataset split | Precision | Recall | Coverage | Unclear rate | False alerts/hour | Count MAE | p95 latency | Notes |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| hist-ppe-v1 | person_ppe_region | test | 1.000 | 1.000 | 0.926 | 0.074 | n/a | n/a | 0.292 | synthetic smoke only - not accuracy evidence |
| mock-person-ppe-v1 | person_ppe | synthetic replay | n/a | n/a | n/a | n/a | n/a | n/a | n/a | Framework demo only |
| mock-utensil-v1 | utensil | synthetic replay | n/a | n/a | n/a | n/a | n/a | n/a | n/a | Framework demo only |

## Failure gallery

| Clip / frame | Camera | Condition | Failure type | Root cause hypothesis | Action |
|---|---|---|---|---|---|
| | | | | | |
