"""Teaching Functions. Three named routes deliberately exercise different failure paths."""
import json
import logging

import azure.functions as func
from requests.exceptions import HTTPError, Timeout

from catalog_client import read_available_count


app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


def reply(**fields):
    return func.HttpResponse(json.dumps(fields), status_code=200, mimetype="application/json")


@app.function_name(name="CatalogRead")
@app.route(route="catalog/read", methods=["GET"])
def catalog_read(req: func.HttpRequest) -> func.HttpResponse:
    return reply(available=read_available_count("available"), state="fresh")


@app.function_name(name="CatalogBusy")
@app.route(route="catalog/busy-demo", methods=["GET"])
def catalog_busy(req: func.HttpRequest) -> func.HttpResponse:
    try:
        return reply(available=read_available_count("busy"), state="fresh")
    except HTTPError as exc:
        if exc.response is None or exc.response.status_code != 503:
            raise
        logging.warning("The example dependency returned HTTP 503.")
        return reply(available=None, state="degraded", reason="dependency_503")


@app.function_name(name="CatalogSlow")
@app.route(route="catalog/slow-demo", methods=["GET"])
def catalog_slow(req: func.HttpRequest) -> func.HttpResponse:
    try:
        return reply(available=read_available_count("slow"), state="fresh")
    except Timeout:
        logging.warning("The example dependency exceeded the one-second read timeout.")
        return reply(available=None, state="degraded", reason="dependency_timeout")


class CatalogValidationError(RuntimeError):
    pass


@app.function_name(name="CatalogValidation")
@app.route(route="catalog/validation-demo", methods=["GET"])
def catalog_validation(req: func.HttpRequest) -> func.HttpResponse:
    read_available_count("available")
    raise CatalogValidationError("Intentional example failure after a successful dependency call.")
