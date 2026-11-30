"""Validate actual authenticated staging responses without printing access credentials."""
import io
import json
import os
import uuid
import zipfile

import httpx

BASE = 'https://staging.app.aplus-solution.de/api/'
client = httpx.Client(base_url=BASE, timeout=45)
email = 'ki-assistant.qa@example.test'
password = open(os.environ['QA_PASSWORD_FILE']).read().strip()
response = client.post('auth/login/', json={'email': email, 'password': password})
response.raise_for_status()
login = response.json()
assert login['user']['role'] == 'admin'
client.headers['Authorization'] = 'Bearer ' + login['access']
assert client.get('assistant/status/').json() == {'enabled': True}
worker = httpx.Client(base_url=BASE, headers={'Authorization': 'Bearer ' + os.environ['QA_WORKER_TOKEN']})
assert worker.get('assistant/status/').json() == {'enabled': False}
assert worker.post('assistant/conversations/', json={}).status_code == 403

conf = client.get('assistant/configuration/').json()
assert conf['enabled'] and conf['provider_configured'], 'Staging provider is unavailable'
conversation = client.post('assistant/conversations/', json={}).json()['id']
path = f'assistant/conversations/{conversation}/'


def query(question):
    with client.stream('POST', path + 'turns/', json={'id': str(uuid.uuid4()), 'question': question}) as stream:
        assert stream.status_code == 200
        events = [json.loads(line) for line in stream.iter_lines() if line]
    assert events[0]['event'] == 'progress' and events[-1]['event'] == 'turn'
    turn = events[-1]['turn']
    assert turn['state'] == 'done' and turn['result']['status'] == 'ok', turn['result']['status']
    return turn


cases = [
    ('DE/H1', 'Wie viele Schichten, Arbeitstage und Nettoarbeitsstunden hatte Dana Fixture vom 01.01.2026 bis zum 30.06.2026?', [(3, 2, 645)]),
    ('DE/month follow-up', 'Und pro Monat?', [(2, 1, 375), (1, 1, 270)]),
    ('EN/annual', 'Across the whole year 2026, list Dana Fixture’s worked shifts, distinct workdays and net working hours by year.', [(5, 4, 1185)]),
    ('EN/SL', 'How many shifts and net hours did Dana Fixture work as SL since July 2026, excluding SK?', [(1, 1, 330)]),
    ('FA/SK', 'Dana Fixture از 2026-07-01 تا 2026-07-31 چند شیفت SK و چند ساعت کار خالص داشته است؟', [(1, 1, 210)]),
]
first = None
for name, question, expected in cases:
    turn = query(question)
    first = first or turn
    values = [(row['worked_shifts'], row['working_days'], row['net_minutes']) for row in turn['result']['totals']]
    assert values == expected, (name, values, expected, turn['plan'])
    newest = next(row for row in client.get('assistant/configuration/').json()['audit'] if row['operation'] == 'chat')
    print(f"STAGING_CASE={name} model={newest['model']} input={newest['input_tokens']} output={newest['output_tokens']} latency_ms={newest['latency_ms']}")
    assert newest['input_tokens'] > 0 and newest['output_tokens'] > 0

history = client.get(path).json()
assert len(history['turns']) == len(cases)
report_path = path + f"turns/{first['id']}/evidence/"
assert client.get(report_path).json()['count'] == 3
pdf = client.get(report_path, params={'file': 'pdf'})
assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF') and b'%%EOF' in pdf.content[-100:]
xlsx = client.get(report_path, params={'file': 'xlsx'})
assert xlsx.status_code == 200
with zipfile.ZipFile(io.BytesIO(xlsx.content)) as archive:
    assert archive.testzip() is None and 'xl/workbook.xml' in archive.namelist()
csv = client.get(report_path, params={'file': 'csv'})
assert csv.status_code == 200 and 'Dana Fixture' in csv.content.decode('utf-8-sig')
print('STAGING_REPORTS=PDF,XLSX,CSV')

request_id = str(uuid.uuid4())
with client.stream('POST', path + 'turns/', json={
    'id': request_id, 'question': 'Wie viele Stunden arbeitete Dana Fixture im Juli 2026?',
}) as stream:
    assert stream.status_code == 200
    lines = stream.iter_lines()
    assert json.loads(next(lines))['event'] == 'progress'
    assert client.post(path + f'turns/{request_id}/cancel/').status_code == 204
    assert all(json.loads(line)['event'] != 'turn' for line in lines if line)
assert client.get(path).json()['turns'][-1]['state'] == 'cancelled'
assert client.get(path + f"turns/{first['id']}/evidence/", params={'file': 'unknown'}).status_code == 400
assert client.get('assistant/configuration/').json()['summary']['estimated_usd'] is not None
print('STAGING_QA_API=PASS login role streaming history cancellation invalid-export cost')
