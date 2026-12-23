"""The token of the managed identity in a new agent: without the azure-identity package, from the identity endpoint of the platform. That endpoint is a
web server in this process and Azure is imitated, so there is no network."""
import base64
import email.message
import io
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPSHandler
from urllib.response import addinfourl

from support import CLIENT, configure, load_tool, stub_identity_module

HEADER = "secret-of-the-endpoint"
MESSAGE = "The agent is new and is still preparing Python. Ask again in 5 minutes."


def token(number=1):
    claims = {"iss": "adc-msi-sidecar", "clientId": CLIENT, "scp": "https://management.azure.com/.default"}
    return "header." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + f".signature{number}"


class Endpoint:
    """The identity endpoint. answers: (status, body, headers) of each request; the last one repeats."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __enter__(self):
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                endpoint.asked.append((self.path, self.headers.get("X-IDENTITY-HEADER")))
                status, body, *more = endpoint.answers.pop(0) if len(endpoint.answers) > 1 else endpoint.answers[0]
                self.send_response(status)
                for name, value in (more[0] if more else {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.env = patch.dict(os.environ, {"IDENTITY_ENDPOINT": f"http://127.0.0.1:{self.server.server_port}/msi/token", "IDENTITY_HEADER": HEADER, "no_proxy": "127.0.0.1"})
        self.env.start()
        return self

    def __exit__(self, *_):
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()


class NewAgentTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        configure(self.tool)
        for change in (patch.dict(sys.modules, {"azure": None, "azure.identity": None}), patch.dict(os.environ)):
            change.start()
            self.addCleanup(change.stop)
        os.environ.pop("IDENTITY_ENDPOINT", None)
        os.environ.pop("IDENTITY_HEADER", None)

    def azure(self):
        """Azure answers that there is nothing, and keeps the authorization of each request."""
        seen = []

        class Azure(HTTPSHandler):
            def https_open(self, request):
                seen.append((request.host, request.get_header("Authorization")))
                answer = addinfourl(io.BytesIO(b'{"data": [], "value": [], "properties": {"columns": [], "rows": []}}'), email.message.Message(), request.full_url, 200)
                answer.msg = "OK"
                return answer
        self.tool.HTTPSHandler = lambda context=None: Azure()
        return seen

    def test_without_the_package_the_review_reads_azure_with_the_token_of_the_endpoint(self):
        seen = self.azure()
        with Endpoint((200, {"access_token": token(), "expires_on": str(int(time.time()) + 300), "token_type": "Bearer"})) as endpoint:
            answer = self.tool.main(operation="query", view="alerts")
        self.assertNotEqual(answer.get("error", {}).get("code"), "dependency_missing")
        self.assertEqual({host for host, _ in seen}, {"management.azure.com"})
        self.assertEqual({value for _, value in seen}, {"Bearer " + token()})
        (path, header), = endpoint.asked  # one token for the whole read
        self.assertEqual((urlsplit(path).path, parse_qs(urlsplit(path).query), header),
                         ("/msi/token", {"api-version": ["2019-08-01"], "resource": ["https://management.azure.com"], "client_id": [CLIENT]}, HEADER))
        for secret in ("signature1", HEADER):
            self.assertNotIn(secret, json.dumps(answer))

    def test_without_the_package_and_without_an_endpoint_that_answers_it_says_when_to_ask_again(self):
        def answer():
            result = self.tool.main(operation="report")
            self.assertEqual((result["status"], result["error"]["code"], result["error"]["message"], result["artifact_status"]), ("error", "dependency_missing", MESSAGE, "not_written"))
        answer()
        with Endpoint((503, {})) as endpoint:
            answer()
        self.assertEqual(len(endpoint.asked), 3)
        with patch.dict(os.environ, {"IDENTITY_ENDPOINT": f"http://127.0.0.1:{endpoint.server.server_port}/msi/token", "IDENTITY_HEADER": HEADER, "no_proxy": "127.0.0.1"}):
            answer()  # nobody listens there any more

    def test_a_token_is_asked_again_before_it_expires(self):
        clock = [1_800_000_000.0]
        with Endpoint(*((200, {"access_token": token(n), "expires_on": str(int(clock[0]) + 300 * n)}) for n in (1, 2)), (200, {"access_token": token(3), "expires_on": str(int(clock[0]))})) as endpoint, \
                patch.object(self.tool.time, "time", lambda: clock[0]):
            identity = self.tool.Identity(CLIENT)
            self.assertEqual([identity.token(), identity.token()], [token(1)] * 2)
            clock[0] += 170
            self.assertEqual(identity.token(), token(1))
            clock[0] += 20  # less than two minutes left
            self.assertEqual([identity.token(), identity.token()], [token(2)] * 2)
            clock[0] += 400
            self.assertEqual([identity.token(), identity.token()], [token(3)] * 2)  # already expired when it comes: it is never kept
        self.assertEqual(len(endpoint.asked), 4)
        self.assertEqual(identity.check, "verified sidecar token from the identity endpoint")

    def test_the_endpoint_cannot_send_the_header_anywhere_else(self):
        with Endpoint((302, {}, {"Location": "/other"}), (200, {"access_token": token(), "expires_on": "4102444800"})) as endpoint:
            result = self.tool.main(operation="report")
        self.assertEqual((result["error"]["code"], [urlsplit(path).path for path, _ in endpoint.asked]), ("authentication_failed", ["/msi/token"]))
        with Endpoint((400, {"error": "Identity not found", "secret": "signature1"})) as endpoint:
            result = self.tool.main(operation="report")
        self.assertIn("Check MANAGED_IDENTITY_CLIENT_ID.", result["error"]["message"])
        self.assertNotRegex(json.dumps(result), "signature1|" + HEADER)
        self.assertEqual(len(endpoint.asked), 1)

    def test_with_the_package_the_endpoint_is_not_used(self):
        stub_identity_module()
        with Endpoint((200, {"access_token": token(), "expires_on": "4102444800"})) as endpoint:
            self.assertEqual(self.tool.Identity(CLIENT).token(), "header.eyJ9.sig")
        self.assertEqual(endpoint.asked, [])


if __name__ == "__main__":
    unittest.main()
