"""Generate credentials or update an existing lab's LAN address."""
import argparse
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

base = Path(__file__).resolve().parents[1]
target = base / '.env'


def configure():
    if target.exists():
        raise SystemExit('Existing .env preserved; edit it manually if needed.')
    passwords = {
        key: 'Lab9!' + secrets.token_hex(20)
        for key in ('POSTGRES_PASSWORD', 'MOODLE_ADMIN_PASSWORD', 'LAB_USER_PASSWORD')
    }
    lines = (base / '.env.example').read_text(encoding='utf-8').splitlines()
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        for line in lines:
            key = line.partition('=')[0]
            stream.write((f'{key}={passwords[key]}' if key in passwords else line) + '\n')
    print('Created private .env; credentials are not printed. Read it locally to sign in.')


def configure_network(url):
    try:
        address = urlsplit(url)
        port = address.port if address.port is not None else 80
    except ValueError:
        raise SystemExit('Use an HTTP URL with a valid LAN host and port.')
    # Restrict this mode to a root URL served by the IPv4 gateway.
    if (
        address.scheme != 'http'
        or not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]+)?', address.netloc)
        or address.hostname in ('localhost', '0.0.0.0')
        or address.hostname.startswith('127.')
        or address.path not in ('', '/')
        or address.query or address.fragment or port == 0
        or any(char.isspace() for char in url)
    ):
        raise SystemExit('Use an HTTP root URL with the server LAN address, e.g. http://192.168.1.50:8080.')

    if not target.is_file():
        raise SystemExit('Run bash manage.sh configure before setting the LAN address.')
    canonical_url = f'http://{address.netloc}'
    settings = {'MOODLE_BIND_IP': '0.0.0.0', 'MOODLE_PORT': str(port), 'MOODLE_URL': canonical_url}
    lines = target.read_text(encoding='utf-8').splitlines()
    for index, line in enumerate(lines):
        key = line.removeprefix('export ').partition('=')[0].strip()
        if key in settings:
            lines[index] = f'{key}={settings[key]}'
    present = {line.partition('=')[0] for line in lines}
    lines.extend(f'{key}={value}' for key, value in settings.items() if key not in present)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=base, delete=False) as output:
        output.write('\n'.join(lines) + '\n')
    os.replace(output.name, target)
    print(f'Moodle LAN URL set to {canonical_url}. Run bash manage.sh up to apply it.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lan-url')
    args = parser.parse_args()
    if args.lan_url is None:
        configure()
    else:
        configure_network(args.lan_url)
