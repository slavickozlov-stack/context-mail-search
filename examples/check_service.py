"""Smoke test for a local service launched on the synthetic demo collection."""

import json
import os
from http.client import HTTPConnection


def check():
    token = os.environ["MAILSEARCH_TOKEN"]

    def call(method, path, *, status=200, body=None, auth=True):
        conn = HTTPConnection("127.0.0.1", 8000, timeout=60)
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        try:
            conn.request(method, path, json.dumps(body) if body else None, headers)
            response = conn.getresponse()
            if response.status != status:
                raise RuntimeError(f"{path} expected {status}, got {response.status}")
            return json.loads(response.read())
        finally:
            conn.close()

    call("GET", "/health", auth=False)
    query = {"query": "Орион"}
    call("POST", "/v1/search", status=401, body=query, auth=False)
    results = call("POST", "/v1/search", body=query)
    if {hit["source"] for hit in results["hits"]} != {"launch.eml", "design.md", "supply.txt"}:
        raise RuntimeError("Укажите демонстрационный каталог при запуске сервиса")
    call("POST", "/v1/reindex")
    call("POST", "/v1/search", status=409, body={**query, "snapshot": results["snapshot"]})
    print("OK · Готовность, авторизация, три результата, обновление и смена снимка")


if __name__ == "__main__":
    check()
