# Seed catalog Functions: controlled failure example

These four Python HTTP triggers are source for a code-reading exercise, not a deployed service. A [loopback-only index](offline_upstream.py) returns 200, returns 503, or delays its response. The [client](catalog_client.py) uses a one-second connect/read timeout, accepts only the three fixed route names and never follows redirects. No incoming request can choose a hostname.

| Function | What actually happens in the local test |
|---|---|
| `CatalogRead` | The index returns 200 with zero available packets. The Function returns a fresh count of zero. |
| `CatalogBusy` | The index returns 503. The [Function](function_app.py) handles that specific response and returns HTTP 200 with degraded state and an **unknown**, not zero, count. |
| `CatalogSlow` | The index waits 1.5 seconds before sending any headers. The client times out at one second; the Function handles the timeout and returns HTTP 200 with degraded state. There is no 503 response. |
| `CatalogValidation` | The index returns 200. The Function then raises an intentional exception instead of returning a successful response to the host. |

With the [requirements](requirements.txt) installed, run `python -m unittest -v test_catalog` from this directory. The tests start the fixture on a temporary loopback port and stop it afterwards. They call the Function handlers directly; they **do not** create Application Insights rows, deploy a Functions host or contact a cloud endpoint. Do not copy the fault routes into production.

The public report uses invented telemetry to illustrate the corresponding signals. Its source links let you inspect the HTTP call and the handling in a different file. A citation proves what a particular commit contains, not that it was deployed or caused an observed failure. In a real application, verify Functions instrumentation, outgoing dependency tracking and sampling separately.
