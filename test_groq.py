import requests
import json

url = 'http://127.0.0.1:8000/api/query/'
headers = {'Content-Type': 'application/json'}
data = {'query': 'What are the main topics discussed?'}

try:
    response = requests.post(url, headers=headers, data=json.dumps(data))
    print(f'Status Code: {response.status_code}')
    if response.status_code == 200:
        result = response.json()
        print('Success! Groq API is working.')
        print(f'Answer: {result.get("answer", "")[:200]}...')
        print(f'Sources: {len(result.get("sources", []))} sources found')
    else:
        print(f'Error: {response.text}')
except Exception as e:
    print(f'Error: {e}')