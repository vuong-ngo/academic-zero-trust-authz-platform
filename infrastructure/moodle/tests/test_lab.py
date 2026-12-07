"""Host-side checks; these do not claim Docker runtime verification."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parents[1]


class LabConfigurationTests(unittest.TestCase):
    def test_private_credentials_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'operations').mkdir()
            shutil.copyfile(LAB / 'operations/configure.py', folder / 'operations/configure.py')
            shutil.copyfile(LAB / '.env.example', folder / '.env.example')
            command = ['python3', str(folder / 'operations/configure.py')]
            subprocess.run(command, check=True, capture_output=True)
            before = (folder / '.env').read_bytes()
            self.assertEqual((folder / '.env').stat().st_mode & 0o777, 0o600)
            passwords = [line.split('=', 1)[1] for line in before.decode().splitlines() if 'PASSWORD=' in line]
            self.assertEqual(len(set(passwords)), 3)
            self.assertTrue(all(len(p) >= 40 for p in passwords))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(before, (folder / '.env').read_bytes())

    def test_compose_dependencies_and_storage(self):
        raw = subprocess.check_output(['docker', 'compose', '--env-file', str(LAB / '.env.example'),
                                       '-f', str(LAB / 'compose.yaml'), 'config', '--format', 'json'])
        configuration = json.loads(raw)
        services = configuration['services']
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
        self.assertEqual(gateway['ports'][0]['host_ip'], '127.0.0.1')
        self.assertEqual(gateway['depends_on']['moodle']['condition'], 'service_healthy')
        self.assertTrue(gateway['read_only'])
        self.assertNotIn('volumes', gateway)
        self.assertEqual([m['source'] for m in services['db']['volumes']], ['pgdata'])
        for name in ('moodle', 'cron', 'init'):
            self.assertEqual([m['source'] for m in services[name]['volumes']], ['moodledata'])
        self.assertNotIn('MOODLE_ADMIN_PASSWORD', services['moodle']['environment'])
        self.assertNotIn('LAB_USER_PASSWORD', services['cron']['environment'])
        self.assertEqual(services['moodle']['build']['dockerfile'], 'www/Dockerfile')
        self.assertEqual(services['db']['image'], 'postgres:16-bookworm')
        for name in ('init', 'cron'):
            self.assertNotIn('build', services[name])
            self.assertEqual(services[name]['image'], services['moodle']['image'])
        self.assertIn('/opt/cron-health.php', services['cron']['healthcheck']['test'])

    def test_build_contexts_remain_inside_lab(self):
        raw = subprocess.check_output(['docker', 'compose', '--env-file', str(LAB / '.env.example'),
                                       '-f', str(LAB / 'compose.yaml'), 'config', '--format', 'json'])
        for service in json.loads(raw)['services'].values():
            if 'build' in service:
                self.assertTrue(Path(service['build']['context']).resolve().is_relative_to(LAB))
                self.assertFalse(service['build'].get('additional_contexts'))

    def test_catalog_matches_assignment_courses(self):
        sample = json.loads((LAB / 'bootstrap/fixtures/data.json').read_text())
        catalog = json.loads((LAB / 'bootstrap/fixtures/catalog.json').read_text())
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

    def test_shell_syntax(self):
        for name in ('manage.sh', 'operations/backup.sh', 'bootstrap/init.sh', 'cron/cron.sh'):
            subprocess.run(['bash', '-n', str(LAB / name)], check=True)


if __name__ == '__main__':
    unittest.main()
