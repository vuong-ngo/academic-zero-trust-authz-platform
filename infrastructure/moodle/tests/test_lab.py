"""Host-side Moodle lab configuration, Dockerfile, path, and fixture tests."""

from __future__ import annotations

import glob
import json
from pathlib import Path
import py_compile
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parents[1]
REPO = LAB.parents[1]


def parse_dockerfile_copy_entries(dockerfile: Path) -> list[tuple[list[str], str]]:
    """Parse multi-line COPY instructions into (sources, destination) tuples."""
    entries: list[tuple[list[str], str]] = []
    logical_lines: list[str] = []
    buffer = ''
    for raw in dockerfile.read_text(encoding='utf-8').splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith('#'):
            continue
        if stripped.endswith('\\'):
            buffer += stripped[:-1] + ' '
        else:
            logical_lines.append((buffer + stripped).strip())
            buffer = ''
    if buffer.strip():
        logical_lines.append(buffer.strip())

    for line in logical_lines:
        if not line.upper().startswith('COPY '):
            continue
        tokens = [t for t in shlex.split(line)[1:] if not t.startswith('--')]
        if len(tokens) >= 2:
            entries.append((tokens[:-1], tokens[-1]))
    return entries


class LabConfigurationTests(unittest.TestCase):
    def test_private_credentials_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'scripts').mkdir()
            shutil.copyfile(LAB / 'scripts/configure.py', folder / 'scripts/configure.py')
            shutil.copyfile(LAB / '.env.example', folder / '.env.example')
            command = ['python3', str(folder / 'scripts/configure.py')]
            subprocess.run(command, check=True, capture_output=True)
            before = (folder / '.env').read_bytes()
            self.assertEqual((folder / '.env').stat().st_mode & 0o777, 0o600)
            passwords = [line.split('=', 1)[1] for line in before.decode().splitlines() if 'PASSWORD=' in line]
            self.assertEqual(len(set(passwords)), 3)
            self.assertTrue(all(len(p) >= 40 for p in passwords))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(before, (folder / '.env').read_bytes())

    def test_lan_configuration_preserves_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'scripts').mkdir()
            shutil.copyfile(LAB / 'scripts/configure.py', folder / 'scripts/configure.py')
            shutil.copyfile(LAB / '.env.example', folder / '.env.example')
            command = ['python3', str(folder / 'scripts/configure.py')]
            subprocess.run(command, check=True, capture_output=True)
            env_path = folder / '.env'
            before = dict(line.split('=', 1) for line in env_path.read_text().splitlines() if '=' in line)

            for url in ('http://localhost:8080', 'https://moodle.example.test', 'http://moodle.example.test/lab'):
                rejected = subprocess.run([*command, '--lan-url', url], capture_output=True)
                self.assertNotEqual(rejected.returncode, 0)
            url = 'http://moodle.example.test:18080'
            subprocess.run([*command, '--lan-url', url + '/'], check=True, capture_output=True)

            after = dict(line.split('=', 1) for line in env_path.read_text().splitlines() if '=' in line)
            self.assertEqual(after, before | {
                'MOODLE_BIND_IP': '0.0.0.0',
                'MOODLE_PORT': '18080',
                'MOODLE_URL': url,
            })
            self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)

    def test_compose_dependencies_and_storage(self):
        raw = subprocess.check_output(
            [
                'docker',
                'compose',
                '--env-file',
                str(LAB / '.env.example'),
                '-f',
                str(LAB / 'docker-compose.yml'),
                'config',
                '--format',
                'json',
            ]
        )
        configuration = json.loads(raw)
        services = configuration['services']
        self.assertEqual(set(services.keys()), {'db', 'init', 'moodle', 'cron', 'gateway'})
        self.assertEqual(services['init']['depends_on']['db']['condition'], 'service_healthy')
        self.assertEqual(services['moodle']['depends_on']['init']['condition'], 'service_completed_successfully')
        self.assertEqual(services['cron']['depends_on']['moodle']['condition'], 'service_healthy')
        self.assertTrue(configuration['networks']['backend']['internal'])
        for name in ('db', 'moodle', 'cron', 'init'):
            service = services[name]
            self.assertEqual(set(service['networks']), {'backend'})
            self.assertNotIn('ports', service)
            self.assertFalse(service.get('privileged', False))
            self.assertTrue(all(mount['type'] == 'volume' for mount in service['volumes']))
        gateway = services['gateway']
        self.assertEqual(set(gateway['networks']), {'entry', 'backend'})
        self.assertEqual(len(gateway['ports']), 1)
        self.assertEqual(gateway['ports'][0]['host_ip'], '0.0.0.0')
        self.assertEqual(int(gateway['ports'][0]['target']), 8080)
        self.assertEqual(gateway['depends_on']['moodle']['condition'], 'service_healthy')
        self.assertTrue(gateway['read_only'])
        self.assertIn('/tmp', gateway.get('tmpfs', []))
        self.assertNotIn('volumes', gateway)
        self.assertEqual([m['source'] for m in services['db']['volumes']], ['pgdata'])
        for name in ('moodle', 'cron', 'init'):
            self.assertEqual([m['source'] for m in services[name]['volumes']], ['moodledata'])
        self.assertNotIn('MOODLE_ADMIN_PASSWORD', services['moodle']['environment'])
        self.assertEqual(services['moodle']['environment']['MOODLE_DEFAULT_LANGUAGE'], 'vi')
        self.assertNotIn('LAB_USER_PASSWORD', services['cron']['environment'])
        self.assertEqual(services['moodle']['build']['dockerfile'], 'docker/app.Dockerfile')
        self.assertEqual(services['gateway']['build']['dockerfile'], 'docker/gateway.Dockerfile')
        self.assertEqual(services['db']['image'], 'postgres:16-bookworm')
        for name in ('init', 'cron'):
            self.assertNotIn('build', services[name])
            self.assertEqual(services[name]['image'], services['moodle']['image'])
        self.assertIn('/opt/cron-health.php', services['cron']['healthcheck']['test'])

    def test_build_contexts_and_dockerfile_copy_sources_not_ignored(self):
        raw = subprocess.check_output(
            [
                'docker',
                'compose',
                '--env-file',
                str(LAB / '.env.example'),
                '-f',
                str(LAB / 'docker-compose.yml'),
                'config',
                '--format',
                'json',
            ]
        )
        def read_rules(path: Path) -> list[str]:
            lines = path.read_text(encoding='utf-8').splitlines()
            return [line for raw_line in lines if (line := raw_line.strip()) and not line.startswith('#')]

        self.assertEqual(read_rules(LAB / '.dockerignore'), ['**'])
        for svc_name, service in json.loads(raw)['services'].items():
            if 'build' not in service:
                continue
            context = Path(service['build']['context']).resolve()
            self.assertTrue(context.is_relative_to(LAB), f'{svc_name} build context escapes lab dir')
            self.assertFalse(service['build'].get('additional_contexts'))

            dockerfile = (context / service['build'].get('dockerfile', 'Dockerfile')).resolve()
            self.assertTrue(dockerfile.is_file(), f'Missing Dockerfile for {svc_name}: {dockerfile}')
            sources = {path for paths, _ in parse_dockerfile_copy_entries(dockerfile) for path in paths}
            self.assertTrue(sources, f'Expected COPY entries in {dockerfile}')
            rules = read_rules(dockerfile.with_suffix(dockerfile.suffix + '.dockerignore'))
            self.assertEqual(rules[0], '**', f'{dockerfile.name}: default should exclude all files')
            self.assertCountEqual(rules[1:], [f'!{path}' for path in sources])
            for path in sources:
                self.assertTrue((context / path).is_file(), f'{dockerfile.name}: missing COPY file {path}')
                self.assertFalse(Path(path).name.startswith('.env'), f'{dockerfile.name}: unexpected env file')
                self.assertIn(Path(path).parts[0], {'config', 'container', 'fixtures'})
            if svc_name == 'gateway':
                self.assertEqual(sources, {'config/nginx/nginx.conf'})

    def test_container_opt_paths_are_installed_by_app_dockerfile(self):
        app_df = LAB / 'docker' / 'app.Dockerfile'
        installed_opt: set[str] = set()
        for sources, dest in parse_dockerfile_copy_entries(app_df):
            if not dest.startswith('/opt/'):
                continue
            if dest.endswith('/'):
                installed_opt.add(dest.rstrip('/'))
                for pattern in sources:
                    for matched in glob.glob(str(LAB / pattern)):
                        path_obj = Path(matched)
                        if path_obj.is_dir():
                            for child in path_obj.rglob('*'):
                                if child.is_file():
                                    installed_opt.add(dest + child.relative_to(path_obj).as_posix())
                        else:
                            installed_opt.add(dest + path_obj.name)
            else:
                installed_opt.add(dest)
        # /opt/moodle-lang and /opt/moodle-source-revision are created via RUN in app.Dockerfile
        app_df_text = app_df.read_text(encoding='utf-8')
        if '/opt/moodle-lang' in app_df_text:
            installed_opt.add('/opt/moodle-lang')
        if '/opt/moodle-source-revision' in app_df_text:
            installed_opt.add('/opt/moodle-source-revision')

        ref_re = re.compile(r'/opt/[A-Za-z0-9._/-]+')
        files_to_scan = [
            LAB / 'docker-compose.yml',
            LAB / 'manage.sh',
            LAB / 'scripts' / 'backup.sh',
            LAB / 'config' / 'moodle' / 'config.php',
            *sorted((LAB / 'container').rglob('*.sh')),
            *sorted((LAB / 'container').rglob('*.php')),
        ]
        missing_refs: list[str] = []
        for src_file in files_to_scan:
            text = src_file.read_text(encoding='utf-8')
            for ref in ref_re.findall(text):
                if ref.endswith('/'):
                    if ref.rstrip('/') not in installed_opt:
                        missing_refs.append(f'{src_file.relative_to(LAB)}: {ref}')
                elif ref not in installed_opt:
                    missing_refs.append(f'{src_file.relative_to(LAB)}: {ref}')
        self.assertEqual(missing_refs, [], f'Uninstalled /opt references: {missing_refs}')

    def test_nginx_gateway_config_matches_readonly_compose_topology(self):
        nginx_conf = (LAB / 'config' / 'nginx' / 'nginx.conf').read_text(encoding='utf-8')
        self.assertIn('listen 8080;', nginx_conf)
        self.assertIn('set $upstream moodle:80;', nginx_conf)
        self.assertIn('pid /tmp/nginx.pid;', nginx_conf)
        for directive in (
            'client_body_temp_path /tmp/',
            'proxy_temp_path /tmp/',
            'fastcgi_temp_path /tmp/',
            'uwsgi_temp_path /tmp/',
            'scgi_temp_path /tmp/',
        ):
            self.assertIn(directive, nginx_conf, f'Read-only gateway requires {directive}')

    def test_catalog_matches_assignment_courses(self):
        sample = json.loads((LAB / 'fixtures/data.json').read_text(encoding='utf-8'))
        catalog = json.loads((LAB / 'fixtures/catalog.json').read_text(encoding='utf-8'))
        self.assertEqual(set(catalog['courses']), set(sample['courses']))
        self.assertEqual(set(catalog['categories']), set(catalog['categories_vi']))
        for code, course in catalog['courses'].items():
            self.assertIn(course['category'], catalog['categories'])
            localized_fields = {'title', 'lesson', 'content', 'example', 'assignment', 'prompt'}
            self.assertEqual(set(course['vi']), localized_fields)
            for field in localized_fields:
                self.assertTrue(course[field].strip())
                self.assertTrue(course['vi'][field].strip())
            assignment = sample['courses'][code]
            self.assertTrue(set(assignment['unenrolled']).isdisjoint(assignment['enrolled']))
            for key in ('instructors', 'enrolled', 'unenrolled'):
                self.assertLessEqual(set(assignment[key]), set(sample['users']))

    def test_fixture_data_matches_canonical_sample_domain(self):
        moodle_data = json.loads((LAB / 'fixtures/data.json').read_text(encoding='utf-8'))
        canonical_data = json.loads((REPO / 'data/sample/data.json').read_text(encoding='utf-8'))
        self.assertEqual(moodle_data['users'], canonical_data['users'])
        self.assertEqual(moodle_data['courses'], canonical_data['courses'])
        self.assertEqual(
            {k: v['khoa'] for k, v in moodle_data['syllabi'].items()},
            {k: v['khoa'] for k, v in canonical_data['syllabi'].items()},
        )

    def test_learning_plan_has_valid_bilingual_assessments_for_each_course(self):
        catalog = json.loads((LAB / 'fixtures/catalog.json').read_text(encoding='utf-8'))
        plan = json.loads((LAB / 'fixtures/learning-plan.json').read_text(encoding='utf-8'))
        self.assertEqual(set(plan['courses']), set(catalog['courses']))
        self.assertGreater(plan['quiz_close_days'], plan['assignment_due_days'])
        self.assertGreater(plan['assignment_due_days'], 0)
        self.assertGreater(plan['quiz_minutes'], 0)
        self.assertGreater(plan['quiz_attempts'], 0)
        for code, course in plan['courses'].items():
            with self.subTest(course=code):
                for field in ('outcome', 'discussion'):
                    self.assertEqual(set(course[field]), {'en', 'vi'})
                    self.assertTrue(all(text.strip() for text in course[field].values()))
                self.assertGreaterEqual(len(course['questions']), 3)
                for question in course['questions']:
                    self.assertTrue(question['en'].strip() and question['vi'].strip())
                    english, vietnamese = question['answers_en'], question['answers_vi']
                    self.assertGreaterEqual(len(english), 2)
                    self.assertEqual(len(english), len(vietnamese))
                    self.assertTrue(all(text.strip() for text in english + vietnamese))
                    self.assertIn(question['correct'], range(len(english)))

    def test_shell_and_python_script_syntax(self):
        for name in ('manage.sh', 'scripts/backup.sh', 'container/bootstrap/init.sh', 'container/cron/cron.sh'):
            subprocess.run(['bash', '-n', str(LAB / name)], check=True)
        for name in ('scripts/configure.py', 'scripts/check-http.py'):
            py_compile.compile(str(LAB / name), doraise=True)


if __name__ == '__main__':
    unittest.main()
