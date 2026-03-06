import requests
import json
import time

url = "http://localhost:8000/api/query/"
payload = {"query": "What did David do on the backend side?"}
headers = {"Content-Type": "application/json"}

try:
    print("Sending request...")
    start = time.time()
    response = requests.post(url, json=payload, headers=headers)
    print(f"Status: {response.status_code}")
    print(f"Time: {time.time() - start:.2f}s")
    print(response.text)
except Exception as e:
    print(e)
