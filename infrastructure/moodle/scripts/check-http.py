"""Check the Moodle login form through its configured public address."""

from html.parser import HTMLParser
import sys
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class LoginForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = set()

    def handle_starttag(self, tag, attrs):
        if tag == 'input':
            self.fields.add(dict(attrs).get('name'))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirect can hide an incorrect gateway address or point at another site.
        return None


def main(base_url):
    url = base_url.rstrip('/')
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.path or parts.query or parts.fragment:
        raise SystemExit('MOODLE_URL must be a root HTTP or HTTPS URL.')
    endpoint = url + '/login/index.php'
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(endpoint, timeout=12) as response:
            if response.status != 200:
                raise SystemExit(f'Gateway login returned HTTP {response.status}.')
            form = LoginForm()
            form.feed(response.read(1024 * 1024).decode('utf-8', errors='replace'))
    except (URLError, TimeoutError) as error:
        raise SystemExit(f'Gateway login check failed at {endpoint}: {error}') from error
    if not {'username', 'password', 'logintoken'} <= form.fields:
        raise SystemExit(f'Gateway responded without the Moodle login form at {endpoint}.')
    print(f'PASS: Moodle login form is reachable through {endpoint}.')


if __name__ == '__main__':
    main(sys.argv[1])
