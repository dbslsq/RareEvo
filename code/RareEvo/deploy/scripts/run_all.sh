#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-python3}"
mkdir -p reports
"$PY" eval/eval_ontology.py --gold data/processed/gold.jsonl --pred artifacts/relations.jsonl --budgets 10,25,50,100,200,500 --output reports/l1_topk.csv
"$PY" eval/standard_baseline.py
"$PY" eval/eval_e2e.py --input reports/e2e_baseline.jsonl --output reports/l3_baseline.json
if [[ "${1:-}" == "--collect" ]]; then
    "$PY" eval/collect_retrieval.py
fi
test -s reports/retrieval_predictions.jsonl || { echo "Run with --collect and three MCP services online" >&2; exit 1; }
"$PY" eval/eval_retrieval.py --input reports/retrieval_predictions.jsonl --output reports/l2_retrieval.json
