"""Check API liveness and the configured album source, not merely HTTP 200."""
import json
from urllib.request import urlopen

with urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3) as response:
    assert json.load(response)['ok']
with urlopen('http://127.0.0.1:8000/api/v1/archive/groups?view=timeline', timeout=3) as response:
    result = json.load(response)
    if not result.get('available'):
        raise SystemExit('Photo library unavailable: check config/library.json and data/library')
