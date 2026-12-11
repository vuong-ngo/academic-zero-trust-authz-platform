"""Unit tests for the Decision API core logic (stdlib host-side) and FastAPI endpoints."""

from __future__ import annotations

import asyncio
import importlib.util
import os
from pathlib import Path
import py_compile
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / 'src' / 'decision-api'
for path in (str(REPO_ROOT), str(API_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.audit import AuditLogger, REQUIRED_AUDIT_FIELDS, percentile, summarize_latencies
from app.config import Settings
from app.reasons import REASON_MESSAGES, resolve_reason_message
from scripts.verification.support import check_nfr04_leakage, load_sample_data

HAS_FASTAPI = (
    importlib.util.find_spec('fastapi') is not None
    and importlib.util.find_spec('httpx') is not None
)


class DecisionApiCoreStdlibTests(unittest.TestCase):
    """Always runs on clean hosts using Python stdlib only."""

    def test_all_api_and_test_modules_compile_cleanly(self):
        for py_file in sorted((API_ROOT / 'app').rglob('*.py')):
            py_compile.compile(str(py_file), doraise=True)
        for directory in ('tests', 'scripts/verification'):
            for py_file in sorted((REPO_ROOT / directory).glob('*.py')):
                py_compile.compile(str(py_file), doraise=True)

    def test_settings_from_env_defaults_and_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = Settings.from_env()
            self.assertEqual(cfg.opa_url, 'http://opa:8181')
            self.assertEqual(cfg.cedar_url, 'http://cedar:8182')
            self.assertEqual(cfg.keycloak_url, 'http://keycloak:8080')
            self.assertEqual(cfg.keycloak_realm, 'k6-lab')
            self.assertEqual(cfg.keycloak_client_id, 'k6-decision-api')
            self.assertEqual(cfg.keycloak_token_client_id, 'k6-lab-runner')
            self.assertTrue(cfg.lab_subject_mode)

        with patch.dict(
            os.environ,
            {
                'KEYCLOAK_LAB_USER_PASSWORD': 'secret-from-keycloak-env',
                'LAB_SUBJECT_MODE': 'false',
                'ENGINE_TIMEOUT_SECONDS': '2.5',
            },
            clear=True,
        ):
            cfg = Settings.from_env()
            self.assertEqual(cfg.lab_user_password, 'secret-from-keycloak-env')
            self.assertFalse(cfg.lab_subject_mode)
            self.assertEqual(cfg.engine_timeout_seconds, 2.5)

    def test_reason_messages_are_nfr04_safe(self):
        domain = load_sample_data()
        for code, message in REASON_MESSAGES.items():
            self.assertTrue(message.strip())
            if code.startswith('DENY_') or code in {'ENGINE_UNAVAILABLE', 'AUTH_INVALID_TOKEN'}:
                for subject in domain['users']:
                    for res_id in list(domain['syllabi']) + list(domain['courses']):
                        violations = check_nfr04_leakage(
                            subject,
                            res_id,
                            {'reason_code': code, 'reason': message},
                            domain,
                        )
                        self.assertEqual(violations, [], f'NFR-04 leakage on {code}: {violations}')

        # Fallback mapping for unrecognized reason codes
        self.assertEqual(resolve_reason_message('UNKNOWN_CODE', allow=True), REASON_MESSAGES['ALLOW_POLICY_GRANTED'])
        self.assertEqual(resolve_reason_message('UNKNOWN_CODE', allow=False), REASON_MESSAGES['DENY_POLICY_REJECTED'])

    def test_percentile_and_latency_summary_accuracy(self):
        self.assertEqual(percentile([], 95.0), 0.0)
        self.assertEqual(percentile([4.25], 95.0), 4.25)
        # 1..100 linear interpolation: p50 = 50.5, p95 = 95.05, p99 = 99.01
        series = [float(i) for i in range(1, 101)]
        self.assertEqual(percentile(series, 50.0), 50.5)
        self.assertEqual(percentile(series, 95.0), 95.05)
        self.assertEqual(percentile(series, 99.0), 99.01)

        summary = summarize_latencies([10.0, 2.0, 4.0, 8.0, 6.0])
        self.assertEqual(summary['min_ms'], 2.0)
        self.assertEqual(summary['mean_ms'], 6.0)
        self.assertEqual(summary['p50_ms'], 6.0)
        self.assertEqual(summary['max_ms'], 10.0)

    def test_audit_logger_append_query_and_metrics_separate_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / 'decisions.jsonl'
            logger = AuditLogger(log_path)

            entries = [
                {
                    'request_id': 'req-1',
                    'timestamp': '2026-12-11T00:00:01Z',
                    'subject': 'gv_cntt_01',
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'decision': 'allow',
                    'allow': True,
                    'reason_code': 'ALLOW_POLICY_GRANTED',
                    'reason': REASON_MESSAGES['ALLOW_POLICY_GRANTED'],
                    'engine': 'opa',
                    'auth_mode': 'lab_subject',
                    'status': 'ok',
                    'latency_ms': 2.0,
                    'engine_latency_ms': 1.0,
                },
                {
                    'request_id': 'req-2',
                    'timestamp': '2026-12-11T00:00:02Z',
                    'subject': 'sv_02',
                    'action': 'view',
                    'resource': {'type': 'course', 'id': 'LMS-ATTT01'},
                    'decision': 'deny',
                    'allow': False,
                    'reason_code': 'DENY_POLICY_REJECTED',
                    'reason': REASON_MESSAGES['DENY_POLICY_REJECTED'],
                    'engine': 'opa',
                    'auth_mode': 'lab_subject',
                    'status': 'ok',
                    'latency_ms': 4.0,
                    'engine_latency_ms': 2.0,
                },
                {
                    'request_id': 'req-3',
                    'timestamp': '2026-12-11T00:00:03Z',
                    'subject': 'sv_01',
                    'action': 'view',
                    'resource': {'type': 'course', 'id': 'LMS-ATTT01'},
                    'decision': 'error',
                    'allow': False,
                    'reason_code': 'ENGINE_UNAVAILABLE',
                    'reason': REASON_MESSAGES['ENGINE_UNAVAILABLE'],
                    'engine': 'keycloak',
                    'auth_mode': 'lab_subject',
                    'status': 'engine_error',
                    'latency_ms': 5000.0,
                    'engine_latency_ms': 5000.0,
                },
            ]
            logger.append_sync(entries[0])
            asyncio.run(logger.append(entries[1]))
            asyncio.run(logger.append(entries[2]))

            for rec in logger.read_all():
                for field in REQUIRED_AUDIT_FIELDS:
                    self.assertIn(field, rec)

            # Querying returns most recent first and honors filters
            total, items = logger.query_logs(engine='opa')
            self.assertEqual(total, 2)
            self.assertEqual([i['request_id'] for i in items], ['req-2', 'req-1'])

            total_err, err_items = logger.query_logs(status='engine_error')
            self.assertEqual(total_err, 1)
            self.assertEqual(err_items[0]['request_id'], 'req-3')

            # Metrics must exclude engine_error samples from allow/deny latency stats
            metrics = logger.compute_metrics()
            self.assertEqual(metrics['total_requests'], 3)
            self.assertEqual(metrics['total_errors'], 1)
            self.assertEqual(metrics['engines']['opa']['allow'], 1)
            self.assertEqual(metrics['engines']['opa']['deny'], 1)
            self.assertEqual(metrics['engines']['opa']['errors'], 0)
            self.assertEqual(metrics['engines']['opa']['p50_ms'], 3.0)
            self.assertEqual(metrics['engines']['keycloak']['errors'], 1)
            self.assertEqual(metrics['engines']['keycloak']['deny'], 0)
            self.assertEqual(metrics['engines']['keycloak']['p95_ms'], 0.0)


@unittest.skipUnless(HAS_FASTAPI, 'fastapi/httpx not installed on host (runs inside decision-api container)')
class DecisionApiEndpointTests(unittest.IsolatedAsyncioTestCase):
    """Full FastAPI HTTP endpoint tests (IF-01, IF-05, 422, 503, bearer_jwt vs lab_subject)."""

    def _build_app(self, *, adapters, lab_subject_mode: bool = True, token_verifier=None):
        from app.main import create_app

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Settings(
            opa_url='http://opa:8181',
            cedar_url='http://cedar:8182',
            keycloak_url='http://keycloak:8080',
            keycloak_realm='k6-lab',
            keycloak_client_id='k6-decision-api',
            keycloak_token_client_id='k6-lab-runner',
            keycloak_client_secret='test-secret',
            lab_user_password='test-password',
            lab_subject_mode=lab_subject_mode,
            engine_timeout_seconds=5.0,
            keycloak_token_refresh_margin_seconds=30.0,
            audit_log_path=str(Path(tmp.name) / 'decisions.jsonl'),
            log_level='INFO',
        )
        return create_app(
            settings=cfg,
            adapters=adapters,
            audit_logger=AuditLogger(cfg.audit_log_path),
            token_verifier=token_verifier,
        )

    async def test_authorize_compare_errors_and_dual_auth_modes(self):
        from httpx import ASGITransport, AsyncClient

        from app.engines.base import EngineResult, EngineUnavailableError, PolicyEngine
        from app.main import InvalidBearerTokenError

        class StubEngine(PolicyEngine):
            def __init__(self, name: str, allow: bool = True, fail: bool = False):
                self.name = name
                self._allow = allow
                self._fail = fail
                self.last_bearer: str | None = None

            async def evaluate(self, *, subject, action, resource_type, resource_id, bearer_token=None):
                self.last_bearer = bearer_token
                if self._fail:
                    raise EngineUnavailableError(self.name, 'simulated timeout')
                return EngineResult(
                    allow=self._allow,
                    decision='allow' if self._allow else 'deny',
                    reason_code='ALLOW_POLICY_GRANTED' if self._allow else 'DENY_POLICY_REJECTED',
                    engine_latency_ms=1.25,
                )

            async def health_check(self):
                return (not self._fail), 0.8, ('down' if self._fail else None)

        async def stub_verifier(token: str) -> str:
            if token == 'valid-jwt':
                return 'gv_cntt_01'
            raise InvalidBearerTokenError('bad token')

        adapters = {
            'keycloak': StubEngine('keycloak', allow=True),
            'opa': StubEngine('opa', allow=True),
            'cedar': StubEngine('cedar', fail=True),
        }

        app = self._build_app(adapters=adapters, token_verifier=stub_verifier)
        transport = ASGITransport(app=app)
        async with app.router.lifespan_context(app), AsyncClient(transport=transport, base_url='http://test') as client:
            # 1. /health reports degraded because cedar is failing
            h = await client.get('/health')
            self.assertEqual(h.status_code, 200)
            self.assertEqual(h.json()['status'], 'degraded')
            ready = await client.get('/ready')
            self.assertEqual(ready.status_code, 503)
            self.assertEqual(ready.json()['engines']['cedar']['status'], 'unavailable')

            # 2. Lab subject mode works for healthy engines
            res = await client.post(
                '/v1/authorize',
                json={
                    'subject': 'gv_cntt_01',
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'engine': 'opa',
                },
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body['allow'])
            self.assertEqual(body['auth_mode'], 'lab_subject')

            # 3. Bearer JWT overrides subject and passes bearer_token to Keycloak adapter
            jwt_res = await client.post(
                '/v1/authorize',
                headers={'Authorization': 'Bearer valid-jwt'},
                json={
                    'subject': 'spoofed_user',
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'engine': 'keycloak',
                },
            )
            self.assertEqual(jwt_res.status_code, 200)
            self.assertEqual(jwt_res.json()['subject'], 'gv_cntt_01')
            self.assertEqual(jwt_res.json()['auth_mode'], 'bearer_jwt')
            self.assertEqual(adapters['keycloak'].last_bearer, 'valid-jwt')

            # 4. Invalid Bearer JWT returns 401
            bad_jwt = await client.post(
                '/v1/authorize',
                headers={'Authorization': 'Bearer expired-jwt'},
                json={
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'engine': 'opa',
                },
            )
            self.assertEqual(bad_jwt.status_code, 401)

            # 5. Engine failure returns HTTP 503 (never coerced into policy deny)
            err_res = await client.post(
                '/v1/authorize',
                json={
                    'subject': 'gv_cntt_01',
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'engine': 'cedar',
                },
            )
            self.assertEqual(err_res.status_code, 503)
            self.assertEqual(err_res.json()['error'], 'ENGINE_UNAVAILABLE')

            # 6. Invalid action returns HTTP 422
            bad_input = await client.post(
                '/v1/authorize',
                json={
                    'subject': 'gv_cntt_01',
                    'action': 'delete',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                    'engine': 'opa',
                },
            )
            self.assertEqual(bad_input.status_code, 422)

            # 7. Compare endpoint marks inconsistent when one engine errors
            cmp_res = await client.post(
                '/v1/authorize/compare',
                json={
                    'subject': 'gv_cntt_01',
                    'action': 'edit',
                    'resource': {'type': 'syllabus', 'id': 'DC-CNTT-001'},
                },
            )
            self.assertEqual(cmp_res.status_code, 200)
            self.assertFalse(cmp_res.json()['consistent'])

            # 8. Audit logs & metrics reflect all recorded calls
            logs = (await client.get('/v1/audit/logs')).json()
            self.assertEqual(logs['total'], 6)
            metrics = (await client.get('/v1/metrics')).json()
            self.assertEqual(metrics['total_errors'], 2)

            adapters['cedar']._fail = False
            ready = await client.get('/ready')
            self.assertEqual(ready.status_code, 200)
            self.assertEqual(ready.json()['status'], 'ok')


if __name__ == '__main__':
    unittest.main()
