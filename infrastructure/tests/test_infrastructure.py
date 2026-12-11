"""Cross-stack infrastructure, path-resolution, and hardening tests (host-side, no daemon required)."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import tempfile
import unittest

INFRA = Path(__file__).resolve().parents[1]
REPO = INFRA.parent
COMPOSE_FILENAME = 'docker-compose.yml'
STACKS = ('decision-api', 'keycloak', 'opa', 'cedar-service', 'moodle')
DB_STACKS = ('keycloak', 'moodle')
STATELESS_SERVICES = {
    ('decision-api', 'decision-api'),
    ('opa', 'opa'),
    ('cedar-service', 'cedar'),
    ('moodle', 'gateway'),
}
DATABASE_SERVICES = {
    ('keycloak', 'keycloak-db'),
    ('moodle', 'db'),
}
KEYCLOAK_IMPORT_FILE = INFRA / 'keycloak' / '.runtime' / 'import' / 'k6-lab-realm.json'
KEYCLOAK_IMPORT_TARGET = '/opt/keycloak/data/import/k6-lab-realm.json'


def build_paths(build: dict) -> tuple[Path, Path]:
    context = Path(build['context']).resolve()
    dockerfile = (context / build.get('dockerfile', 'Dockerfile')).resolve()
    return context, dockerfile


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        key, sep, value = stripped.partition('=')
        if sep:
            values[key.strip()] = value.strip()
    return values


def render_compose_json(
    stack: str,
    env_file: Path,
    *,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
    use_discovery: bool = False,
) -> dict:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    stack_dir = INFRA / stack
    compose_options = ['--project-directory', str(stack_dir), '-f', str(stack_dir / COMPOSE_FILENAME)]
    if use_discovery:
        env.pop('COMPOSE_FILE', None)
        compose_options = []
    raw = subprocess.check_output(
        [
            'docker',
            'compose',
            *compose_options,
            '--env-file',
            str(env_file),
            'config',
            '--format',
            'json',
        ],
        cwd=cwd or REPO,
        env=env,
    )
    return json.loads(raw)


def render_root_compose_json() -> dict:
    env = os.environ.copy()
    env.pop('COMPOSE_FILE', None)
    raw = subprocess.check_output(
        ['docker', 'compose', 'config', '--format', 'json'],
        cwd=REPO,
        env=env,
    )
    return json.loads(raw)


class InfrastructureStandardsTests(unittest.TestCase):
    def test_all_stacks_have_uniform_layout_hardening_and_loopback_ports(self):
        published_ports: dict[str, str] = {}
        for stack in STACKS:
            stack_dir = INFRA / stack
            self.assertTrue((stack_dir / COMPOSE_FILENAME).is_file(), f'Missing {COMPOSE_FILENAME} for {stack}')
            self.assertTrue((stack_dir / 'README.md').is_file(), f'Missing README.md for {stack}')
            env_example = stack_dir / '.env.example'
            self.assertTrue(env_example.is_file(), f'Missing .env.example for {stack}')
            if stack in DB_STACKS:
                self.assertTrue((stack_dir / 'docker-compose.db.yml').is_file(), f'Missing docker-compose.db.yml for {stack}')

            cfg = render_compose_json(stack, env_example)
            networks_cfg = cfg.get('networks', {})

            for svc_name, svc in cfg['services'].items():
                self.assertIn(
                    'no-new-privileges:true',
                    svc.get('security_opt', []),
                    f'{stack}/{svc_name} missing no-new-privileges:true',
                )
                logging = svc.get('logging', {})
                self.assertEqual(
                    logging.get('driver'),
                    'json-file',
                    f'{stack}/{svc_name} missing json-file log rotation',
                )
                self.assertEqual(logging.get('options', {}).get('max-size'), '10m')
                self.assertEqual(str(logging.get('options', {}).get('max-file')), '3')

                if (stack, svc_name) in STATELESS_SERVICES:
                    self.assertTrue(svc.get('read_only'), f'{stack}/{svc_name} must be read_only')
                    self.assertIn('ALL', svc.get('cap_drop', []), f'{stack}/{svc_name} must drop ALL capabilities')

                if (stack, svc_name) in DATABASE_SERVICES:
                    self.assertNotIn('ports', svc, f'{stack}/{svc_name} database must not expose host ports')
                    svc_nets = list(svc.get('networks', {}).keys())
                    self.assertEqual(len(svc_nets), 1, f'{stack}/{svc_name} must sit on a single internal network')
                    self.assertTrue(
                        networks_cfg[svc_nets[0]].get('internal'),
                        f'{stack}/{svc_name} network {svc_nets[0]} must be internal: true',
                    )

                for port in svc.get('ports', []):
                    expected_bind = '0.0.0.0' if (stack, svc_name) == ('moodle', 'gateway') else '127.0.0.1'
                    self.assertEqual(
                        port.get('host_ip'),
                        expected_bind,
                        f'{stack}/{svc_name} unexpected default bind address',
                    )
                    published = str(port.get('published'))
                    self.assertNotIn(
                        published,
                        published_ports,
                        f'Port collision on {published} between {published_ports.get(published)} and {stack}/{svc_name}',
                    )
                    published_ports[published] = f'{stack}/{svc_name}'

        self.assertEqual(set(published_ports.keys()), {'8000', '8080', '8081', '8181', '8182'})

    def _assert_compose_paths_exist(self, cfg: dict, label: str) -> None:
        for svc_name, svc in cfg['services'].items():
            if 'build' in svc:
                context, dockerfile = build_paths(svc['build'])
                self.assertTrue(context.is_dir(), f'{label}/{svc_name}: build context missing: {context}')
                self.assertTrue(dockerfile.is_file(), f'{label}/{svc_name}: Dockerfile missing: {dockerfile}')

            for mount in svc.get('volumes', []):
                if mount.get('type') != 'bind':
                    continue
                source = Path(mount['source']).resolve()
                self.assertTrue(mount.get('read_only'), f'{label}/{svc_name}: bind mount {source} must be read_only')
                # Compose v2.32 omits false values from the rendered bind object.
                self.assertFalse(
                    mount.get('bind', {}).get('create_host_path', False),
                    f'{label}/{svc_name}: bind mount {source} should set create_host_path: false',
                )
                # The generated Keycloak realm file may be absent before running render.
                if svc_name == 'keycloak' and mount.get('target') == KEYCLOAK_IMPORT_TARGET:
                    self.assertEqual(source, KEYCLOAK_IMPORT_FILE)
                else:
                    self.assertTrue(source.exists(), f'{label}/{svc_name}: bind mount source missing: {source}')

    def test_all_build_contexts_dockerfiles_and_bind_mounts_resolve_from_every_cwd(self):
        # 1. Unified root docker-compose.yml
        root_cfg = render_root_compose_json()
        self._assert_compose_paths_exist(root_cfg, 'root')
        for service, stack in (('cedar', 'cedar-service'), ('decision-api', 'decision-api')):
            self.assertEqual(
                build_paths(root_cfg['services'][service]['build']),
                (REPO / 'src' / stack, INFRA / stack / 'docker' / 'app.Dockerfile'),
            )

        # 2. Every standalone stack invoked both from repo root and from inside the stack directory
        for stack in STACKS:
            env_example = INFRA / stack / '.env.example'
            from_root = render_compose_json(stack, env_example, cwd=REPO)
            from_stack = render_compose_json(stack, env_example, cwd=INFRA / stack, use_discovery=True)
            self._assert_compose_paths_exist(from_root, f'{stack}@repo-root')
            self._assert_compose_paths_exist(from_stack, f'{stack}@stack-dir')
            self.assertEqual(set(from_root['services']), set(from_stack['services']))

            # Resolved build context and bind sources must be identical regardless of invocation CWD
            for svc_name in from_root['services']:
                if 'build' in from_root['services'][svc_name]:
                    stack_build = build_paths(from_stack['services'][svc_name]['build'])
                    self.assertEqual(
                        build_paths(from_root['services'][svc_name]['build']),
                        stack_build,
                    )
                    if svc_name in root_cfg['services']:
                        self.assertEqual(build_paths(root_cfg['services'][svc_name]['build']), stack_build)
                root_binds = {
                    m['target']: Path(m['source']).resolve()
                    for m in from_root['services'][svc_name].get('volumes', [])
                    if m.get('type') == 'bind'
                }
                stack_binds = {
                    m['target']: Path(m['source']).resolve()
                    for m in from_stack['services'][svc_name].get('volumes', [])
                    if m.get('type') == 'bind'
                }
                self.assertEqual(root_binds, stack_binds)
                if svc_name in root_cfg['services']:
                    unified_binds = {
                        m['target']: Path(m['source']).resolve()
                        for m in root_cfg['services'][svc_name].get('volumes', [])
                        if m.get('type') == 'bind'
                    }
                    self.assertEqual(unified_binds, stack_binds, f'{svc_name}: root Compose mount differs')

    def test_cedar_opa_keycloak_mount_targets_match_dockerfile_env_and_cli_args(self):
        # Cedar: Dockerfile ENV paths must exist inside the mounted host paths in infrastructure/cedar-service/docker-compose.yml
        cedar_cfg = render_compose_json('cedar-service', INFRA / 'cedar-service' / '.env.example')
        cedar_svc = cedar_cfg['services']['cedar']
        cedar_mounts = {
            m['target']: Path(m['source']).resolve()
            for m in cedar_svc['volumes']
            if m.get('type') == 'bind'
        }
        self.assertEqual(cedar_mounts['/policies'], (REPO / 'policies' / 'cedar').resolve())
        self.assertEqual(cedar_mounts['/data/data.json'], (REPO / 'data' / 'sample' / 'data.json').resolve())

        _, cedar_dockerfile = build_paths(cedar_svc['build'])
        env_pairs = dict(re.findall(r'(CEDAR_[A-Z_]+)=([^\s\\]+)', cedar_dockerfile.read_text(encoding='utf-8')))
        for key in ('CEDAR_SCHEMA_PATH', 'CEDAR_POLICIES_PATH', 'CEDAR_DATA_PATH'):
            self.assertIn(key, env_pairs, f'Missing {key} in {cedar_dockerfile.relative_to(REPO)}')
            container_path = env_pairs[key]
            matched_host = None
            for target, host_src in cedar_mounts.items():
                if container_path == target:
                    matched_host = host_src
                    break
                if container_path.startswith(target.rstrip('/') + '/'):
                    rel = container_path[len(target.rstrip('/')) + 1:]
                    matched_host = host_src / rel
                    break
            self.assertIsNotNone(matched_host, f'Cedar ENV {key}={container_path} not covered by compose bind mounts')
            self.assertTrue(matched_host.is_file(), f'Cedar ENV {key}={container_path} -> missing host file {matched_host}')

        # Cedar .dockerignore must exclude target/ without ignoring build inputs
        cedar_ignore = (REPO / 'src' / 'cedar-service' / '.dockerignore')
        self.assertTrue(cedar_ignore.is_file(), 'Missing src/cedar-service/.dockerignore (prevents sending target/ to Docker)')
        ignore_lines = {line.strip() for line in cedar_ignore.read_text(encoding='utf-8').splitlines() if line.strip()}
        self.assertIn('target/', ignore_lines)
        for required in ('Cargo.toml', 'Cargo.lock', 'src', 'src/'):
            self.assertNotIn(required, ignore_lines)

        # API Dockerfile & .dockerignore checks
        api_ignore = REPO / 'src' / 'decision-api' / '.dockerignore'
        self.assertTrue(api_ignore.is_file(), 'Missing src/decision-api/.dockerignore')
        api_ignore_lines = {line.strip() for line in api_ignore.read_text(encoding='utf-8').splitlines() if line.strip()}
        for required in ('pyproject.toml', 'app', 'app/'):
            self.assertNotIn(required, api_ignore_lines)
        self.assertTrue((REPO / 'src' / 'decision-api' / 'pyproject.toml').is_file())
        self.assertTrue((REPO / 'src' / 'decision-api' / 'app' / 'main.py').is_file())

        # OPA: command args must match mounted /policies and /data/data.json
        opa_cfg = render_compose_json('opa', INFRA / 'opa' / '.env.example')
        opa_svc = opa_cfg['services']['opa']
        opa_mounts = {
            m['target']: Path(m['source']).resolve()
            for m in opa_svc['volumes']
            if m.get('type') == 'bind'
        }
        self.assertEqual(opa_mounts['/policies'], (REPO / 'policies' / 'opa').resolve())
        self.assertEqual(opa_mounts['/data/data.json'], (REPO / 'data' / 'sample' / 'data.json').resolve())
        self.assertTrue((opa_mounts['/policies'] / 'authz.rego').is_file())
        self.assertTrue((opa_mounts['/policies'] / 'server.rego').is_file())
        self.assertIn('--authorization=basic', opa_svc['command'])
        self.assertIn('/policies', opa_svc['command'])
        self.assertIn('/data/data.json', opa_svc['command'])

        # Both projects must bind the exact artifact produced by the renderer.
        for cfg in (render_compose_json('keycloak', INFRA / 'keycloak' / '.env.example'), render_root_compose_json()):
            kc_svc = cfg['services']['keycloak']
            self.assertIn('--import-realm', kc_svc['command'])
            kc_mounts = {m['target']: Path(m['source']).resolve() for m in kc_svc['volumes'] if m.get('type') == 'bind'}
            self.assertEqual(kc_mounts, {KEYCLOAK_IMPORT_TARGET: KEYCLOAK_IMPORT_FILE})

    def test_root_docker_compose_includes_all_authz_engines_on_shared_network(self):
        root_compose = REPO / COMPOSE_FILENAME
        self.assertTrue(root_compose.is_file(), 'Missing root docker-compose.yml')
        cfg = render_root_compose_json()
        services = cfg['services']
        self.assertEqual(set(services.keys()), {'keycloak-db', 'keycloak', 'opa', 'cedar', 'decision-api'})
        for svc_name in ('keycloak', 'opa', 'cedar', 'decision-api'):
            self.assertIn('authz_net', services[svc_name]['networks'])
        self.assertEqual(set(services['keycloak-db']['networks'].keys()), {'keycloak_backend'})
        self.assertTrue(cfg['networks']['keycloak_backend']['internal'])
        for svc_with_hc in ('keycloak-db', 'keycloak', 'cedar', 'decision-api'):
            self.assertIn('healthcheck', services[svc_with_hc], f'Missing healthcheck on {svc_with_hc}')

    def test_keycloak_postgres_and_admin_are_fully_customizable_via_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_env = Path(tmp) / '.env'
            custom_env.write_text(
                '\n'.join(
                    [
                        'KEYCLOAK_BIND_IP=127.0.0.1',
                        'KEYCLOAK_PORT=18081',
                        'KEYCLOAK_HOSTNAME=http://localhost:18081',
                        'KEYCLOAK_DB_IMAGE=postgres:16-alpine',
                        'KEYCLOAK_DB_HOST=custom-pg-host',
                        'KEYCLOAK_DB_PORT=5433',
                        'KEYCLOAK_DB_NAME=custom_kc_db',
                        'KEYCLOAK_DB_USER=custom_kc_user',
                        'KEYCLOAK_DB_PASSWORD=custom_db_pass',
                        'KEYCLOAK_ADMIN_USER=custom_admin',
                        'KEYCLOAK_ADMIN_PASSWORD=custom_admin_pass',
                        'KEYCLOAK_CLIENT_SECRET=custom_client_secret',
                        'KEYCLOAK_LAB_USER_PASSWORD=custom_user_pass',
                    ]
                )
                + '\n',
                encoding='utf-8',
            )
            cfg = render_compose_json('keycloak', custom_env)
            db_svc = cfg['services']['keycloak-db']
            kc_env = cfg['services']['keycloak']['environment']
            self.assertEqual(db_svc['image'], 'postgres:16-alpine')
            self.assertEqual(db_svc['environment']['POSTGRES_DB'], 'custom_kc_db')
            self.assertEqual(db_svc['environment']['POSTGRES_USER'], 'custom_kc_user')
            self.assertEqual(kc_env['KC_DB_URL_HOST'], 'custom-pg-host')
            self.assertEqual(str(kc_env['KC_DB_URL_PORT']), '5433')
            self.assertEqual(kc_env['KC_DB_URL_DATABASE'], 'custom_kc_db')
            self.assertEqual(kc_env['KC_DB_USERNAME'], 'custom_kc_user')
            self.assertEqual(kc_env['KC_BOOTSTRAP_ADMIN_USERNAME'], 'custom_admin')
            self.assertEqual(kc_env['KC_HOSTNAME'], 'http://localhost:18081')
            self.assertEqual(kc_env['KC_HEALTH_ENABLED'], 'true')
            self.assertEqual(cfg['services']['keycloak']['ports'][0]['published'], '18081')
            self.assertIn('healthcheck', cfg['services']['keycloak'])
            self.assertTrue(cfg['networks']['keycloak_backend']['internal'])

    def test_moodle_admin_user_comes_from_env_not_hardcoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_env = Path(tmp) / '.env'
            text = (INFRA / 'moodle' / '.env.example').read_text(encoding='utf-8')
            text = text.replace('MOODLE_ADMIN_USER=admin', 'MOODLE_ADMIN_USER=custom_moodle_admin')
            text = text.replace('MOODLE_SITE_NAME=Moodle LMS', 'MOODLE_SITE_NAME=Custom LMS')
            custom_env.write_text(text, encoding='utf-8')
            cfg = render_compose_json('moodle', custom_env)
            init_env = cfg['services']['init']['environment']
            self.assertEqual(init_env['MOODLE_ADMIN_USER'], 'custom_moodle_admin')
            self.assertEqual(init_env['MOODLE_SITE_NAME'], 'Custom LMS')

    def test_keycloak_configure_and_render_from_pure_json_policies(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            kc_dir = temp_root / 'infrastructure' / 'keycloak'
            kc_scripts = kc_dir / 'scripts'
            kc_scripts.mkdir(parents=True)
            shutil.copyfile(INFRA / 'keycloak' / '.env.example', kc_dir / '.env.example')
            shutil.copyfile(INFRA / 'keycloak' / 'scripts' / 'render_realm.py', kc_scripts / 'render_realm.py')

            pol_dir = temp_root / 'policies' / 'keycloak'
            pol_dir.mkdir(parents=True)
            shutil.copyfile(REPO / 'policies' / 'keycloak' / 'realm-template.json', pol_dir / 'realm-template.json')
            shutil.copyfile(REPO / 'policies' / 'keycloak' / 'authorization-settings.json', pol_dir / 'authorization-settings.json')

            script = str(kc_scripts / 'render_realm.py')
            subprocess.run(['python3', script, 'configure'], cwd=temp_root, check=True, capture_output=True)
            env_path = kc_dir / '.env'
            self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)
            content = env_path.read_text(encoding='utf-8')
            self.assertNotIn('replace-for-lab', content)
            for key in (
                'KEYCLOAK_BIND_IP=',
                'KEYCLOAK_PORT=',
                'KEYCLOAK_DB_IMAGE=',
                'KEYCLOAK_DB_HOST=',
                'KEYCLOAK_DB_PORT=',
                'KEYCLOAK_DB_NAME=',
                'KEYCLOAK_DB_USER=',
                'KEYCLOAK_ADMIN_USER=',
                'KEYCLOAK_DB_PASSWORD=',
                'KEYCLOAK_ADMIN_PASSWORD=',
                'KEYCLOAK_CLIENT_SECRET=',
                'KEYCLOAK_LAB_USER_PASSWORD=',
            ):
                self.assertIn(key, content)

            before = env_path.read_bytes()
            subprocess.run(['python3', script, 'configure'], cwd=temp_root, check=True, capture_output=True)
            self.assertEqual(before, env_path.read_bytes())

            credentials = {
                'KEYCLOAK_CLIENT_SECRET': 'sample"client\\secret',
                'KEYCLOAK_LAB_USER_PASSWORD': 'sample"lab\\password',
            }
            env_lines = []
            for line in content.splitlines():
                key = line.partition('=')[0]
                env_lines.append(f"{key}='{credentials[key]}' # lab value" if key in credentials else line)
            env_path.write_text('\n'.join(env_lines) + '\n', encoding='utf-8')

            subprocess.run(['python3', script, 'render'], cwd=kc_scripts, check=True, capture_output=True)
            runtime_dir = kc_dir / '.runtime'
            rendered_path = temp_root / KEYCLOAK_IMPORT_FILE.relative_to(REPO)
            self.assertEqual(runtime_dir.stat().st_mode & 0o777, 0o700)
            self.assertTrue(rendered_path.is_file())
            self.assertEqual(rendered_path.stat().st_mode & 0o777, 0o444)
            rendered_raw = rendered_path.read_text(encoding='utf-8')
            self.assertNotIn('${KEYCLOAK_CLIENT_SECRET}', rendered_raw)
            self.assertNotIn('${KEYCLOAK_LAB_USER_PASSWORD}', rendered_raw)
            rendered = json.loads(rendered_raw)
            api_client = next(c for c in rendered['clients'] if c['clientId'] == 'k6-decision-api')
            self.assertEqual(rendered_path.name, f"{rendered['realm']}-realm.json")
            self.assertEqual(api_client['secret'], credentials['KEYCLOAK_CLIENT_SECRET'])
            for user in rendered['users']:
                self.assertEqual(user['credentials'][0]['value'], credentials['KEYCLOAK_LAB_USER_PASSWORD'])
            self.assertEqual(
                api_client['authorizationSettings'],
                json.loads((pol_dir / 'authorization-settings.json').read_text(encoding='utf-8')),
            )

    def test_authz_stacks_have_no_manage_sh_wrappers_and_scripts_compile(self):
        for removed in (
            INFRA / 'manage.sh',
            INFRA / 'decision-api' / 'manage.sh',
            INFRA / 'keycloak' / 'manage.sh',
            INFRA / 'opa' / 'manage.sh',
            INFRA / 'cedar-service' / 'manage.sh',
        ):
            self.assertFalse(removed.exists(), f'Unexpected wrapper script still present: {removed}')
        subprocess.run(['bash', '-n', str(INFRA / 'moodle' / 'manage.sh')], check=True)
        py_compile.compile(str(INFRA / 'keycloak' / 'scripts' / 'render_realm.py'), doraise=True)
        for py_file in sorted((REPO / 'src' / 'decision-api' / 'app').rglob('*.py')):
            py_compile.compile(str(py_file), doraise=True)

    def test_env_example_ports_match_verify_engines_defaults(self):
        kc_env = parse_env_file(INFRA / 'keycloak' / '.env.example')
        opa_env = parse_env_file(INFRA / 'opa' / '.env.example')
        cedar_env = parse_env_file(INFRA / 'cedar-service' / '.env.example')
        runner_src = (REPO / 'scripts' / 'verification' / 'verify_engines.py').read_text(encoding='utf-8')
        expected_snippet = (
            f"ports = {{'keycloak': {kc_env['KEYCLOAK_PORT']}, "
            f"'opa': {opa_env['OPA_PORT']}, "
            f"'cedar': {cedar_env['CEDAR_PORT']}}}"
        )
        self.assertIn(expected_snippet, runner_src)

    def test_markdown_relative_links_resolve_to_existing_targets(self):
        md_files = [REPO / 'README.md']
        for folder in ('data', 'docs', 'infrastructure', 'policies', 'src', 'tests', 'scripts', 'reports'):
            md_files.extend((REPO / folder).rglob('*.md'))

        link_re = re.compile(r'\[[^\]]+\]\(([^)]+)\)')
        broken: list[str] = []
        for md in sorted(set(md_files)):
            for lineno, line in enumerate(md.read_text(encoding='utf-8').splitlines(), 1):
                for match in link_re.finditer(line):
                    target = match.group(1).strip()
                    if target.startswith(('http://', 'https://', 'mailto:', '#', 'file://')):
                        continue
                    path_part = target.split('#', 1)[0]
                    if not path_part:
                        continue
                    resolved = (md.parent / path_part).resolve()
                    if not resolved.exists():
                        broken.append(f'{md.relative_to(REPO)}:{lineno} -> {target}')
        self.assertEqual(broken, [], f'Broken Markdown relative links:\n' + '\n'.join(broken))

    def test_traceability_matrix_csv_covers_all_requirements_and_valid_code_paths(self):
        csv_path = REPO / 'docs' / 'verification' / 'requirements-traceability.csv'
        self.assertTrue(csv_path.is_file(), f'Missing {csv_path.relative_to(REPO)}')
        with csv_path.open('r', encoding='utf-8', newline='') as stream:
            rows = list(csv.DictReader(stream))
        req_ids = {row['Ma_Yeu_Cau'] for row in rows}
        expected_ids = (
            {f'FR-0{i}' for i in range(1, 9)}
            | {f'NFR-0{i}' for i in range(1, 5)}
            | {f'IF-0{i}' for i in range(1, 6)}
            | {f'DR-0{i}' for i in range(1, 5)}
        )
        self.assertEqual(req_ids, expected_ids)
        for row in rows:
            for item in row['Tap_Tin_Cai_Dat'].split(';'):
                rel = item.strip()
                if not rel or '*' in rel:
                    continue
                self.assertTrue(
                    (REPO / rel).exists(),
                    f"Traceability row {row['Ma_Yeu_Cau']} references missing file: {rel}",
                )


if __name__ == '__main__':
    unittest.main()
