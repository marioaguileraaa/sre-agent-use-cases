import json
import os
import unittest
from unittest.mock import patch

import azure.functions as func

from function_app import CatalogValidationError, app
from offline_upstream import running_index


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.handlers = {f.get_function_name(): f.get_user_function() for f in app.get_functions()}
        fixture = running_index()
        port = fixture.__enter__()
        cls.addClassCleanup(fixture.__exit__, None, None, None)
        env = patch.dict(os.environ, {"SEED_FIXTURE_PORT": str(port)})
        env.start()
        cls.addClassCleanup(env.stop)

    def invoke(self, name):
        req = func.HttpRequest("GET", "http://127.0.0.1/example", body=b"")
        return self.handlers[name](req)

    def test_success_can_return_measured_zero(self):
        response = self.invoke("CatalogRead")
        self.assertEqual((response.status_code, json.loads(response.get_body())), (200, {"available": 0, "state": "fresh"}))

    def test_dependency_503_is_handled_without_inventing_a_count(self):
        response = self.invoke("CatalogBusy")
        self.assertEqual((response.status_code, json.loads(response.get_body())),
                         (200, {"available": None, "state": "degraded", "reason": "dependency_503"}))

    def test_delayed_response_is_a_client_timeout_not_an_http_503(self):
        response = self.invoke("CatalogSlow")
        self.assertEqual((response.status_code, json.loads(response.get_body())),
                         (200, {"available": None, "state": "degraded", "reason": "dependency_timeout"}))

    def test_explicit_error_reaches_the_host_after_the_successful_read(self):
        with self.assertRaises(CatalogValidationError):
            self.invoke("CatalogValidation")
