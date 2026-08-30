import urllib.request
import json
for pkg in ['drain3-ankcorn', 'drain3-improved']:
    try:
        url = f'https://pypi.org/pypi/{pkg}/json'
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"{pkg} version {data['info']['version']} requires: {data['info']['requires_dist']}")
    except Exception as e:
        print(f"Failed for {pkg}: {e}")
