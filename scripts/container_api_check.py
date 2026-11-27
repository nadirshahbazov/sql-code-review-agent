"""Check the container's built-in browser workflow over HTTP."""

import json
import sys
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener

url = sys.argv[1]
client = build_opener(HTTPCookieProcessor(CookieJar()))
headers = {}


def request(path, *, method="GET", body=None):
    data = None
    request_headers = dict(headers)
    if body is not None:
        data = json.dumps(body).encode()
        request_headers["Content-Type"] = "application/json"
    with client.open(
        Request(url + path, data=data, headers=request_headers, method=method), timeout=30
    ) as response:
        return response.read() if response.status != 204 else None


assert b"</html>" in request("/")
assert b"--ink" in request("/static/base.css")

example = json.loads(request("/api/examples/null"))
result = json.loads(request("/api/reviews", method="POST", body=example))
assert result["coverage"] == "full" and result["gate"] == "fail"
assert [(finding["rule_id"], finding["span"]["start_line"]) for finding in result["findings"]] == [
    ("NULL001", 3)
]
review_id = result["review_id"]
request(f"/api/reviews/{review_id}", method="DELETE")
print("Container browser assets and SQL evidence passed.")
