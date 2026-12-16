# Evaluation Datasets (`screenwriter_agent_students`)

- `basic-dataset.json`: Single-case smoke dataset (`The Server Echo`, 6-page psychological thriller).
- `screenplay-eval-dataset.json`: 3-genre full evaluation dataset (Family Drama, Sci-Fi Thriller, Absurd Comedy) validating the 10-page limit, Fountain dialogue formatting, Sorkin/McKee/Wilder dramatic craft, and sequential MCP archiving.

Run with:
```bash
agents-cli eval run \
  --dataset tests/eval/datasets/screenplay-eval-dataset.json \
  --config tests/eval/eval_config.yaml
```
