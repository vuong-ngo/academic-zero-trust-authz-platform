"""Host-side 3-engine authorization matrix, policy parity, and NFR consistency tests."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.verification.support import check_nfr04_leakage, load_cases, load_sample_data

KEYCLOAK_POLICY_DIR = REPO_ROOT / 'policies' / 'keycloak'
OPA_POLICY_DIR = REPO_ROOT / 'policies' / 'opa'
CEDAR_POLICY_DIR = REPO_ROOT / 'policies' / 'cedar'


def load_keycloak_declarative_realm() -> dict:
    realm = json.loads((KEYCLOAK_POLICY_DIR / 'realm-template.json').read_text(encoding='utf-8'))
    authz = json.loads((KEYCLOAK_POLICY_DIR / 'authorization-settings.json').read_text(encoding='utf-8'))
    api_client = next(c for c in realm['clients'] if c['clientId'] == 'k6-decision-api')
    api_client['authorizationSettings'] = authz
    return realm


def simulate_keycloak_uma(realm: dict, subject: str, action: str, resource_type: str, resource_id: str) -> str:
    """Evaluate declarative Keycloak authorizationSettings identically to UMA decision mode."""
    users = {u['username']: u for u in realm['users']}
    user = users.get(subject)
    if user is None or not user.get('enabled', True):
        return 'deny'

    user_roles = set(user.get('realmRoles', []))
    role_id_to_name = {
        r['id']: r['name']
        for r in realm['roles']['realm']
        if 'id' in r
    }

    api_client = next(c for c in realm['clients'] if c['clientId'] == 'k6-decision-api')
    authz = api_client['authorizationSettings']
    resource_name = f'{resource_type}:{resource_id}'
    valid_resources = {
        r['name']: {s['name'] for s in r.get('scopes', [])}
        for r in authz['resources']
    }
    if resource_name not in valid_resources or action not in valid_resources[resource_name]:
        return 'deny'

    policies_by_name = {p['name']: p for p in authz['policies']}
    matching_perms = []
    for p in authz['policies']:
        if p['type'] != 'scope':
            continue
        res_list = json.loads(p['config']['resources'])
        scope_list = json.loads(p['config']['scopes'])
        if resource_name in res_list and action in scope_list:
            matching_perms.append(p)

    if not matching_perms:
        return 'deny'

    perm_results: list[bool] = []
    for perm in matching_perms:
        applied = json.loads(perm['config']['applyPolicies'])
        votes = []
        for pol_name in applied:
            pol = policies_by_name[pol_name]
            if pol['type'] == 'role':
                req_roles = json.loads(pol['config']['roles'])
                allowed = any(role_id_to_name.get(r['id']) in user_roles for r in req_roles)
                votes.append(allowed)
        perm_granted = any(votes) if perm['decisionStrategy'] == 'AFFIRMATIVE' else all(votes)
        perm_results.append(perm_granted)

    if authz.get('decisionStrategy') == 'AFFIRMATIVE':
        return 'allow' if any(perm_results) else 'deny'
    return 'allow' if all(perm_results) else 'deny'


class PolicyMatrixAndNfrTests(unittest.TestCase):
    def test_keycloak_policies_are_pure_json_and_referentially_valid(self):
        self.assertEqual(
            list(KEYCLOAK_POLICY_DIR.glob('*.py')),
            [],
            'policies/keycloak/ must contain pure JSON policies, not Python code',
        )
        realm_text = (KEYCLOAK_POLICY_DIR / 'realm-template.json').read_text(encoding='utf-8')
        self.assertIn('${KEYCLOAK_CLIENT_SECRET}', realm_text)
        self.assertIn('${KEYCLOAK_LAB_USER_PASSWORD}', realm_text)
        self.assertNotIn('Lab@2026!', realm_text)
        self.assertNotIn('doi-bi-mat-lab', realm_text)

        realm = load_keycloak_declarative_realm()
        role_ids = {r['id']: r['name'] for r in realm['roles']['realm'] if 'id' in r}
        role_names = {r['name'] for r in realm['roles']['realm']}
        for user in realm['users']:
            for role in user.get('realmRoles', []):
                self.assertIn(role, role_names, f"User {user['username']} references undefined role {role}")

        authz = next(c for c in realm['clients'] if c['clientId'] == 'k6-decision-api')['authorizationSettings']
        self.assertEqual(authz['policyEnforcementMode'], 'ENFORCING')
        resource_names = {r['name'] for r in authz['resources']}
        scope_names = {s['name'] for s in authz['scopes']}
        policies_by_name = {p['name']: p for p in authz['policies']}

        for pol in authz['policies']:
            if pol['type'] == 'role':
                for role_ref in json.loads(pol['config']['roles']):
                    self.assertIn(role_ref['id'], role_ids, f"Policy {pol['name']} references unknown role UUID")
            elif pol['type'] == 'scope':
                for res in json.loads(pol['config']['resources']):
                    self.assertIn(res, resource_names, f"Permission {pol['name']} references unknown resource {res}")
                for scope in json.loads(pol['config']['scopes']):
                    self.assertIn(scope, scope_names, f"Permission {pol['name']} references unknown scope {scope}")
                for applied in json.loads(pol['config']['applyPolicies']):
                    self.assertIn(applied, policies_by_name, f"Permission {pol['name']} references unknown policy {applied}")

    def test_keycloak_realm_matches_canonical_sample_data(self):
        domain = load_sample_data()
        realm = load_keycloak_declarative_realm()

        # Clients required for token issuance (k6-lab-runner) and UMA evaluation (k6-decision-api)
        clients = {c['clientId']: c for c in realm['clients']}
        self.assertIn('k6-lab-runner', clients)
        self.assertTrue(clients['k6-lab-runner']['directAccessGrantsEnabled'])
        self.assertIn('k6-decision-api', clients)
        self.assertTrue(clients['k6-decision-api']['authorizationServicesEnabled'])

        realm_users = {u['username']: u for u in realm['users']}
        self.assertEqual(set(realm_users.keys()), set(domain['users'].keys()))

        for uid, udata in domain['users'].items():
            roles = set(realm_users[uid]['realmRoles'])
            self.assertIn(udata['role'], roles)
            self.assertEqual(realm_users[uid]['attributes']['khoa'], [udata['khoa']])
            if udata['role'] == 'giang_vien':
                self.assertIn(f"faculty:{udata['khoa']}:instructor", roles)
                # CT06 boundary: secondary faculties must NOT grant faculty instructor role
                for sec_khoa in udata.get('khoa_phu', []):
                    self.assertNotIn(f'faculty:{sec_khoa}:instructor', roles)

        for cid, cdata in domain['courses'].items():
            for uid in cdata['instructors']:
                self.assertIn(f'course:{cid}:instructor', realm_users[uid]['realmRoles'])
            for uid in cdata['enrolled']:
                self.assertIn(f'course:{cid}:student', realm_users[uid]['realmRoles'])
            for uid in cdata.get('unenrolled', []):
                self.assertNotIn(f'course:{cid}:student', realm_users[uid]['realmRoles'])

    def test_keycloak_json_policies_match_all_15_shared_cases_and_boundaries(self):
        cases = load_cases()
        self.assertEqual(len(cases), 15, 'Expected 15 shared cases in data/sample/cases.yaml (NFR-02)')
        self.assertEqual(sum(1 for c in cases if c['expected'] == 'allow'), 5)
        self.assertEqual(sum(1 for c in cases if c['expected'] == 'deny'), 10)
        self.assertEqual(len({c['id'] for c in cases}), 15)

        realm = load_keycloak_declarative_realm()
        for case in cases:
            actual = simulate_keycloak_uma(
                realm,
                case['subject'],
                case['action'],
                case['resource']['type'],
                case['resource']['id'],
            )
            self.assertEqual(
                actual,
                case['expected'],
                f"Keycloak JSON policy mismatch on {case['id']}: expected {case['expected']}, got {actual}",
            )

        # Boundary checks: CT06 primary faculty allowed, unknown resources / mismatched types / invalid actions denied
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_kiem_2khoa', 'edit', 'syllabus', 'DC-CNTT-001'), 'allow')
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_kiem_2khoa', 'view', 'syllabus', 'DC-CNTT-001'), 'allow')
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_kiem_2khoa', 'edit', 'syllabus', 'DC-TOAN-001'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_cntt_01', 'edit', 'syllabus', 'DC-UNKNOWN-999'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'sv_01', 'view', 'course', 'LMS-UNKNOWN-999'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_cntt_01', 'edit', 'course', 'DC-CNTT-001'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'sv_01', 'view', 'syllabus', 'LMS-ATTT01'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'gv_cntt_01', 'delete', 'syllabus', 'DC-CNTT-001'), 'deny')
        self.assertEqual(simulate_keycloak_uma(realm, 'khach_la', 'view', 'course', 'LMS-ATTT01'), 'deny')

    def test_opa_policy_structure_test_coverage_and_server_lockdown(self):
        authz_rego = (OPA_POLICY_DIR / 'authz.rego').read_text(encoding='utf-8')
        server_rego = (OPA_POLICY_DIR / 'server.rego').read_text(encoding='utf-8')
        authz_test = (OPA_POLICY_DIR / 'authz_test.rego').read_text(encoding='utf-8')

        # authz.rego checks
        self.assertIn('package k6.authz', authz_rego)
        self.assertIn('import rego.v1', authz_rego)
        self.assertIn('default allow := false', authz_rego)
        self.assertIn('unenrolled', authz_rego)
        self.assertNotIn('khoa_phu', authz_rego, 'CT06 rule forbids granting access via khoa_phu')

        # server.rego lockdown checks
        self.assertIn('package system.authz', server_rego)
        self.assertIn('default allow := false', server_rego)
        self.assertIn('input.path == ["health"]', server_rego)
        self.assertIn('input.path == ["v1", "data", "k6", "authz", "decision"]', server_rego)

        # authz_test.rego covers every shared case ID from cases.yaml
        test_lower = authz_test.lower()
        for case in load_cases():
            cid = case['id'].lower()
            self.assertRegex(
                test_lower,
                rf'test_{re.escape(cid)}_',
                f'policies/opa/authz_test.rego missing unit test for shared case {case["id"]}',
            )
        self.assertIn('test_system_authz_allows_decision_and_health_only', authz_test)

    def test_cedar_schema_policies_and_rust_default_paths(self):
        schema = (CEDAR_POLICY_DIR / 'schema.cedarschema').read_text(encoding='utf-8')
        policies = (CEDAR_POLICY_DIR / 'policies.cedar').read_text(encoding='utf-8')
        cedar_manifest_dir = REPO_ROOT / 'src' / 'cedar-service'
        rust_main_path = cedar_manifest_dir / 'src' / 'main.rs'
        rust_main = rust_main_path.read_text(encoding='utf-8')

        for entity in ('entity User', 'entity Syllabus', 'entity Course'):
            self.assertIn(entity, schema)
        for action in ('action "view"', 'action "edit"'):
            self.assertIn(action, schema)

        for policy_id in (
            'fr01_syllabus_edit',
            'fr01_syllabus_view',
            'fr03_course_view_enrolled',
            'fr05_course_view_instructor',
            'fr05_course_edit_instructor',
        ):
            self.assertIn(f'@id("{policy_id}")', policies)
        self.assertNotIn('khoa_phu', policies, 'CT06 rule forbids granting access via khoa_phu')

        # Verify default relative paths compiled into src/cedar-service/src/main.rs resolve from src/cedar-service/
        for default_rel in re.findall(r'configured_path\("[^"]+",\s*"([^"]+)"\)', rust_main):
            resolved = (cedar_manifest_dir / '../..' / default_rel).resolve()
            self.assertTrue(resolved.is_file(), f'src/cedar-service/src/main.rs default path missing: {default_rel} -> {resolved}')
        for relative_path in re.findall(r'include_str!\("([^"]+)"\)', rust_main):
            self.assertTrue((rust_main_path.parent / relative_path).is_file(), relative_path)

    def test_single_shared_cases_yaml_nfr02(self):
        case_files = [p.relative_to(REPO_ROOT).as_posix() for p in REPO_ROOT.rglob('cases.yaml')]
        self.assertEqual(case_files, ['data/sample/cases.yaml'])

    def test_nfr01_no_hardcoded_lab_secrets_in_tracked_config_and_policies(self):
        forbidden_literals = ('Lab@2026!', 'doi-bi-mat-lab')
        scan_dirs = [REPO_ROOT / 'policies', REPO_ROOT / 'infrastructure', REPO_ROOT / 'src']
        for base in scan_dirs:
            for path in base.rglob('*'):
                if not path.is_file():
                    continue
                if any(part in {'.runtime', '__pycache__', 'target', 'backups'} for part in path.parts):
                    continue
                if path.name == '.env' or path.suffix in {'.pyc', '.png', '.jpg', '.zip', '.docx'}:
                    continue
                if path.resolve() == Path(__file__).resolve():
                    continue
                text = path.read_text(encoding='utf-8', errors='ignore')
                for secret in forbidden_literals:
                    self.assertNotIn(secret, text, f'NFR-01 violation: hardcoded secret {secret!r} in {path.relative_to(REPO_ROOT)}')

    def test_nfr04_reason_codes_and_leakage_detector(self):
        domain = load_sample_data()
        usernames = set(domain['users'].keys())
        resource_ids = set(domain['syllabi'].keys()) | set(domain['courses'].keys())

        for source_file in (OPA_POLICY_DIR / 'authz.rego', REPO_ROOT / 'src' / 'cedar-service' / 'src' / 'engine.rs'):
            text = source_file.read_text(encoding='utf-8')
            codes = set(re.findall(r'"((?:ALLOW|DENY)_[A-Z0-9_]+)"', text))
            self.assertTrue(codes, f'No reason codes found in {source_file}')
            for code in codes:
                lower = code.lower()
                for uid in usernames:
                    self.assertNotIn(uid.lower(), lower, f'Reason code {code} leaked user {uid}')
                for rid in resource_ids:
                    self.assertNotIn(rid.lower(), lower, f'Reason code {code} leaked resource {rid}')

        # Verify shared leakage detector catches leaked user/resource IDs and passes neutral reasons
        clean = check_nfr04_leakage(
            'sv_02',
            'LMS-ATTT01',
            {'reason_code': 'DENY_POLICY_REJECTED', 'reason': 'Không có quyền truy cập tài nguyên.'},
            domain,
        )
        self.assertEqual(clean, [])
        leaked_user = check_nfr04_leakage(
            'sv_02',
            'LMS-ATTT01',
            {'reason_code': 'DENY_POLICY_REJECTED', 'reason': 'Chỉ sv_01 được phép xem khóa học.'},
            domain,
        )
        self.assertTrue(any('sv_01' in v for v in leaked_user))
        leaked_res = check_nfr04_leakage(
            'gv_cntt_01',
            'DC-TOAN-001',
            {'reason_code': 'DENY_POLICY_REJECTED', 'reason': 'Chỉ được sửa DC-CNTT-001.'},
            domain,
        )
        self.assertTrue(any('DC-CNTT-001' in v for v in leaked_res))

    def test_sample_data_integrity(self):
        domain = load_sample_data()
        users = domain['users']
        self.assertGreaterEqual(len({s['khoa'] for s in domain['syllabi'].values()}), 2)
        for course_id, course in domain['courses'].items():
            enrolled = set(course['enrolled'])
            unenrolled = set(course.get('unenrolled', []))
            self.assertTrue(enrolled.isdisjoint(unenrolled), f'Conflicting enrolment in {course_id}')
            for uid in course['instructors']:
                self.assertEqual(users[uid]['role'], 'giang_vien')
            for uid in enrolled | unenrolled:
                self.assertEqual(users[uid]['role'], 'sinh_vien')


if __name__ == '__main__':
    unittest.main()
