"""Create private lab configuration without overwriting existing credentials."""
from pathlib import Path
import secrets

base = Path(__file__).resolve().parents[1]
target = base / '.env'
if target.exists():
    raise SystemExit('Existing .env preserved; edit it manually if needed.')
text = (base / '.env.example').read_text()
for key in ('POSTGRES_PASSWORD', 'MOODLE_ADMIN_PASSWORD', 'LAB_USER_PASSWORD'):
    lines = text.splitlines()
    text = '\n'.join(key + '=Lab9!' + secrets.token_hex(20) if line.startswith(key + '=') else line for line in lines) + '\n'
fd = __import__('os').open(target, __import__('os').O_WRONLY | __import__('os').O_CREAT | __import__('os').O_EXCL, 0o600)
with __import__('os').fdopen(fd, 'w') as stream:
    stream.write(text)
print('Created private .env; credentials are not printed. Read it locally to sign in.')
