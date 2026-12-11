# Host-side tests

| Suite                                                    | Coverage                                                                                                                                         |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| [test_decision_api.py](test_decision_api.py)             | API configuration, audit logging, safe denial reasons, latency summaries and FastAPI endpoints. The endpoint test requires the API dependencies. |
| [test_policy_conformance.py](test_policy_conformance.py) | Keycloak policy simulation, shared fixtures, OPA and Cedar policy structure, and denial-reason checks.                                           |

```bash
python3 -m unittest discover -s tests -v
```

See the [infrastructure tests](../infrastructure/README.md) for Compose and Moodle checks and [live verification tools](../scripts/verification/README.md) for HTTP conformance and benchmarks.
