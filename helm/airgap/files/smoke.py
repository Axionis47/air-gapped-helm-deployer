"""Check the three workloads and public egress from an isolated test pod."""

import json
import os
import socket
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


HTTP = build_opener(ProxyHandler({}))


def request(method: str, url: str, value: dict | None = None) -> dict:
    body = json.dumps(value).encode() if value is not None else None
    with HTTP.open(
        Request(url, data=body, headers={"Content-Type": "application/json"}, method=method), timeout=30
    ) as response:
        return json.load(response)


def check_vector() -> None:
    collection = "http://qdrant:6333/collections/offline_demo"
    try:
        request("GET", collection)
    except HTTPError as exc:
        if exc.code != 404:
            raise
        request("PUT", collection, {"vectors": {"size": 2, "distance": "Cosine"}})

    request("PUT", f"{collection}/points?wait=true", {
        "points": [{"id": 1, "vector": [1.0, 0.0], "payload": {"message": "offline ready"}}]
    })
    point = request("GET", f"{collection}/points/1")["result"]
    if point["payload"]["message"] != "offline ready":
        raise RuntimeError("Qdrant did not return the seeded record.")
    print("Verified Qdrant upsert and lookup.", flush=True)


def check_model() -> None:
    response = request("POST", "http://llm:8000/v1/completions", {
        "model": "offline-model", "prompt": "Reply with the word ready:", "max_tokens": 8, "temperature": 0,
    })
    text = response["choices"][0]["text"].strip()
    if not text or (os.environ["MODEL_PROFILE"] == "fixture" and text != "offline ready"):
        raise RuntimeError("Unexpected model completion.")
    print("Verified a local model completion.", flush=True)


def check_egress() -> None:
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=3):
            pass
    except TimeoutError:
        print("Public TCP egress timed out as expected.", flush=True)
    except OSError as exc:
        if exc.errno not in (1, 13, 101, 113):
            raise
        print(f"Public TCP egress was denied by the network ({exc.errno}).", flush=True)
    else:
        raise RuntimeError("Public TCP egress was reachable.")


if __name__ == "__main__":
    check_vector()
    check_model()
    check_egress()
