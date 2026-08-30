import subprocess
import json
versions = ['2.14.7', '2.14.0', '1.0', '0.4.1']
for v in versions:
    print(f'Testing fastmcp=={v}')
    subprocess.run(['pip', 'install', f'fastmcp=={v}', 'drain3==0.9.11'])
    res = subprocess.run(['pip', 'check'], capture_output=True, text=True)
    if 'No broken requirements found' in res.stdout:
        print(f'Success: {v}')
        break
