# Live verification tools

| Tool | Purpose |
|---|---|
| [verify_engines.py](verify_engines.py) | Runs the shared decision cases directly against Keycloak, OPA and Cedar. |
| [verify_conformance.py](verify_conformance.py) | Checks decisions, audit records and denial reasons through the Decision API. |
| [benchmark_engines.py](benchmark_engines.py) | Measures decision latency through the Decision API using the same repeated cases for each engine. |
| [support.py](support.py) | Shares the fixtures, HTTP client, output path and denial-reason checks. |

Start the authorization stack, then run from the repository root.

```bash
python3 scripts/verification/verify_engines.py keycloak opa cedar --wait
python3 scripts/verification/verify_conformance.py --wait --export-evidence
python3 scripts/verification/benchmark_engines.py --warmup-rounds 100 --rounds 1000 --export-evidence
```

All tools read [the shared case table](../../data/sample/cases.yaml). Conformance and benchmark exports go to [reports/evidence/](../../reports/README.md). See the [verification guide](../../docs/verification/testing-guide.md) for startup and prerequisites.
