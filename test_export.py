import requests
import sys

r = requests.get('http://localhost:8000/api/list/')
data = r.json()
transcript_id = None
for project, files in data.items():
    if files:
        transcript_id = files[0]['id']
        break

if not transcript_id:
    print("No transcripts found")
    sys.exit(1)

export_url = f"http://localhost:8000/api/transcript/{transcript_id}/items/export/?export_format=csv"
print(f"Requesting {export_url}")
r2 = requests.get(export_url)
print(f"Export Status: {r2.status_code}")
print(f"Export Content: {r2.text[:200]}")
