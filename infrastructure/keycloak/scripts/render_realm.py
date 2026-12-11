"""Generate private Keycloak lab .env and render runtime realm JSON from policies/keycloak/*.json."""

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import NamedTemporaryFile

KEYCLOAK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = KEYCLOAK_DIR.parents[1]
POLICY_DIR = REPO_ROOT / 'policies' / 'keycloak'
RUNTIME_DIR = KEYCLOAK_DIR / '.runtime'
REALM_IMPORT_PATH = RUNTIME_DIR / 'import' / 'k6-lab-realm.json'

SECRET_KEYS = (
    'KEYCLOAK_DB_PASSWORD',
    'KEYCLOAK_ADMIN_PASSWORD',
    'KEYCLOAK_CLIENT_SECRET',
    'KEYCLOAK_LAB_USER_PASSWORD',
)

def configure() -> None:
    target = KEYCLOAK_DIR / '.env'
    if target.exists():
        print('Existing Keycloak configuration retained.')
        return
    template = (KEYCLOAK_DIR / '.env.example').read_text(encoding='utf-8').splitlines()
    generated = {key: secrets.token_hex(24) for key in SECRET_KEYS}
    rendered_lines = []
    for line in template:
        key, separator, _ = line.partition('=')
        if separator and key.strip() in generated:
            rendered_lines.append(f'{key.strip()}={generated[key.strip()]}')
        else:
            rendered_lines.append(line)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write('\n'.join(rendered_lines) + '\n')
    print('Created private Keycloak configuration in .env; credentials are not printed.')


def load_credentials() -> dict[str, str]:
    env_path = REPO_ROOT / os.environ.get('KEYCLOAK_ENV_FILE', 'infrastructure/keycloak/.env')
    if not env_path.is_file():
        raise SystemExit('Run `python3 infrastructure/keycloak/scripts/render_realm.py configure` first.')

    # Let Compose resolve .env quoting, expansion and exported overrides into JSON.
    model = {
        'services': {
            'realm': {
                'image': 'scratch',
                'environment': {key: f'${{{key}:-}}' for key in SECRET_KEYS},
            },
        },
    }
    try:
        result = subprocess.run(
            ['docker', 'compose', '--env-file', str(env_path), '-f', '-', 'config', '--format', 'json'],
            cwd=REPO_ROOT,
            input=json.dumps(model),
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit('Compose could not read the Keycloak environment. Check Docker Compose and the .env syntax.')
    values = json.loads(result.stdout)['services']['realm']['environment']
    if any(not values.get(key) or values[key] == 'replace-for-lab' for key in SECRET_KEYS):
        raise SystemExit('The Keycloak .env is missing generated lab credentials.')
    return values


def assemble_realm(creds: dict[str, str]) -> dict:
    realm = json.loads((POLICY_DIR / 'realm-template.json').read_text(encoding='utf-8'))
    authz_settings = json.loads((POLICY_DIR / 'authorization-settings.json').read_text(encoding='utf-8'))
    api_client = next(c for c in realm['clients'] if c['clientId'] == 'k6-decision-api')
    api_client['secret'] = creds['KEYCLOAK_CLIENT_SECRET']
    api_client['authorizationSettings'] = authz_settings
    for user in realm['users']:
        for credential in user.get('credentials', []):
            if credential.get('value') == '${KEYCLOAK_LAB_USER_PASSWORD}':
                credential['value'] = creds['KEYCLOAK_LAB_USER_PASSWORD']
    return realm


def render() -> None:
    realm = assemble_realm(load_credentials())
    if REALM_IMPORT_PATH.name != f"{realm['realm']}-realm.json":
        raise SystemExit('The realm name in realm-template.json must match the Compose import filename.')

    RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    REALM_IMPORT_PATH.parent.mkdir(mode=0o700, exist_ok=True)
    # Docker mounts the single file, which must be readable by Keycloak's runtime UID.
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=REALM_IMPORT_PATH.parent, delete=False) as output:
        json.dump(realm, output, indent=2)
        output.write('\n')
    os.chmod(output.name, 0o444)
    os.replace(output.name, REALM_IMPORT_PATH)
    print(f'Rendered {REALM_IMPORT_PATH.relative_to(REPO_ROOT)} from policies/keycloak/*.json.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['configure', 'render', 'prepare'])
    command = parser.parse_args().command
    if command in ('configure', 'prepare'):
        configure()
    if command in ('render', 'prepare'):
        render()
