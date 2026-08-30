import urllib.request
import json
url = 'https://pypi.org/simple/'
req = urllib.request.Request(url)
with urllib.request.urlopen(req) as response:
    data = response.read().decode('utf-8')
    for line in data.split('\n'):
        if 'drain3' in line.lower():
            print(line)
