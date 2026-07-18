# Contributing

Use Python 3.11+ and `uv`. Completion logic must remain deterministic and evidence-based. LLM sampling
may propose criteria and verification plans, but must never write pass/fail evidence or bypass command
approval. Every trust-boundary and ledger change requires failure-path tests.
