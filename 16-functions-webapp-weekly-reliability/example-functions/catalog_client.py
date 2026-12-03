"""The demonstration's only outgoing client talks to a fixed loopback fixture."""
import os

import requests


ROUTES = {"available", "busy", "slow"}


class InvalidIndexResponse(ValueError):
    pass


def read_available_count(route):
    if route not in ROUTES:
        raise ValueError("Unknown fixture route.")
    port = int(os.environ.get("SEED_FIXTURE_PORT", "8765"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid fixture port.")
    url = f"http://127.0.0.1:{port}/{route}"
    with requests.Session() as client:
        client.trust_env = False
        with client.get(url, timeout=(1, 1), allow_redirects=False) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise InvalidIndexResponse("Expected an HTTP 200 from the fixture.")
            payload = response.json()
    count = payload.get("available") if isinstance(payload, dict) else None
    if type(count) is not int or count < 0:
        raise InvalidIndexResponse("The index did not report an availability count.")
    return count
