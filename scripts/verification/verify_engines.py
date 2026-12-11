"""Compare native Keycloak, OPA, and Cedar decisions with the shared case table."""

import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from infrastructure.keycloak.scripts.render_realm import load_credentials
from scripts.verification.support import load_cases, load_sample_data

REALM = 'k6-lab'
UMA_GRANT = 'urn:ietf:params:oauth:grant-type:uma-ticket'
HTTP = build_opener(ProxyHandler({}))


def request(url, *, payload=None, form=None, token=None):
    headers = {'Accept': 'application/json'}
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    if form is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        body = urlencode(form).encode()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    try:
        with HTTP.open(Request(url, data=body, headers=headers), timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        try:
            return error.code, json.load(error)
        except (ValueError, UnicodeDecodeError):
            return error.code, {}


def load_keycloak_password():
    password = os.getenv('KEYCLOAK_LAB_USER_PASSWORD')
    if password:
        return password
    return load_credentials()['KEYCLOAK_LAB_USER_PASSWORD']


class Keycloak:
    def __init__(self, url):
        self.endpoint = url + f'/realms/{REALM}/protocol/openid-connect/token'
        self.password = load_keycloak_password()
        self.users = load_sample_data()['users']
        self.tokens = {}

    def decide(self, request_body):
        subject = request_body['subject']
        if subject not in self.tokens:
            status, payload = request(self.endpoint, form={
                'grant_type': 'password', 'client_id': 'k6-lab-runner',
                'username': subject, 'password': self.password,
            })
            if status in (400, 401) and payload.get('error') == 'invalid_grant' and subject not in self.users:
                return 'deny'
            if status != 200 or not payload.get('access_token'):
                raise RuntimeError(f'Keycloak token issuance failed (HTTP {status}, {payload.get("error")})')
            self.tokens[subject] = payload['access_token']
        resource = request_body['resource']
        permission = f'{resource["type"]}:{resource["id"]}#{request_body["action"]}'
        status, payload = request(self.endpoint, form={
            'grant_type': UMA_GRANT, 'audience': 'k6-decision-api',
            'permission': permission, 'response_mode': 'decision',
        }, token=self.tokens[subject])
        if status == 200 and payload.get('result') is True:
            return 'allow'
        if status == 403 and payload.get('error') == 'access_denied':
            return 'deny'
        raise RuntimeError(f'Keycloak decision failed (HTTP {status}, {payload.get("error")})')


def decide_opa(url, payload):
    status, response = request(url + '/v1/data/k6/authz/decision', payload={'input': payload})
    if status != 200 or response.get('result', {}).get('decision') not in ('allow', 'deny'):
        raise RuntimeError(f'OPA did not return a decision (HTTP {status})')
    return response['result']['decision']


def decide_cedar(url, payload):
    status, response = request(url + '/v1/authorize', payload=payload)
    if status != 200 or response.get('decision') not in ('allow', 'deny'):
        raise RuntimeError(f'Cedar did not return a decision (HTTP {status})')
    return response['decision']


def wait_until_ready(url, path, timeout=180):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if request(url + path)[0] == 200:
                return
        except (URLError, TimeoutError):
            pass
        time.sleep(2)
    raise RuntimeError(f'No successful readiness response from {url + path}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', nargs='+', choices=['keycloak', 'opa', 'cedar'])
    parser.add_argument('--wait', action='store_true', help='Wait for a newly started service.')
    args = parser.parse_args()
    cases = load_cases()
    if not cases:
        parser.error("The shared case table is empty.")
    failed = False
    for engine in args.engine:
        ports = {'keycloak': 8081, 'opa': 8181, 'cedar': 8182}
        url = os.getenv(f'{engine.upper()}_URL', f'http://127.0.0.1:{ports[engine]}').rstrip('/')
        if args.wait:
            path = f'/realms/{REALM}/.well-known/openid-configuration' if engine == 'keycloak' else '/health'
            wait_until_ready(url, path)
        keycloak = Keycloak(url) if engine == 'keycloak' else None
        failures = 0
        for case in cases:
            payload = {key: case[key] for key in ('subject', 'action', 'resource')}
            try:
                if keycloak:
                    result = keycloak.decide(payload)
                elif engine == 'opa':
                    result = decide_opa(url, payload)
                else:
                    result = decide_cedar(url, payload)
            except (RuntimeError, URLError, TimeoutError) as error:
                print(f'{engine} {case["id"]}: ERROR {error}')
                failures += 1
                continue
            if result != case['expected']:
                failures += 1
                print(f'{engine} {case["id"]}: expected {case["expected"]}, got {result}')
        print(f'{engine}: {len(cases) - failures}/{len(cases)} matched')
        failed |= bool(failures)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
