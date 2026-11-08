"""P01-02 verification: DB2Rest gateway auth & isolation (standalone, not pytest-collected).

Probes the local DB2Rest gateway defined in compose.yaml:
  - health endpoint works without auth
  - business reads require a valid API key (X-API-KEY header)
  - writes are rejected at the gateway auth layer
  - application-db (skilltailor) tables are unreachable through the gateway

Reads DB2REST_API_KEY from the root .env; never prints the key.
Run: backend/.venv/Scripts/python.exe backend/tests/p01_02_verify_gateway.py
"""
import json
import pathlib
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[3]
BASE = "http://127.0.0.1:8080"

env = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

API_KEY = env["DB2REST_API_KEY"]


def call(method, path, key=None, body=None):
    req = urllib.request.Request(BASE + path, method=method)
    if key:
        req.add_header("X-API-KEY", key)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return -1, repr(e)


def show(label, status, text, limit=220):
    snippet = text[:limit].replace("\n", " ")
    print(f"[{status}] {label} :: {snippet}")


results = []

# 1) health endpoint needs no auth
s, t = call("GET", "/actuator/health")
show("health(no key)", s, t)
results.append(("health_no_key", s == 200 and '"UP"' in t))

# 2) read without key -> denied
s, t = call("GET", "/v1/rdbms/db/orders?limit=1")
show("orders(no key)", s, t)
results.append(("orders_no_key_denied", s in (401, 403)))

# 3) wrong key -> denied
s, t = call("GET", "/v1/rdbms/db/orders?limit=1", key="totally-wrong-key")
show("orders(bad key)", s, t)
results.append(("orders_bad_key_denied", s in (401, 403)))

# 4) valid key -> 200 with rows (orders PK column is named id)
s, t = call("GET", "/v1/rdbms/db/orders?limit=2", key=API_KEY)
show("orders(good key)", s, t, 260)
ok = s == 200
if ok:
    try:
        rows = json.loads(t)
        ok = isinstance(rows, list) and len(rows) >= 1 and "id" in rows[0]
    except Exception:  # noqa: BLE001
        ok = False
results.append(("orders_good_key_rows", ok))

# 5) filter id==30 -> exactly one row with customer_id=27
s, t = call("GET", "/v1/rdbms/db/orders?filter=id==30", key=API_KEY)
show("orders filter==30", s, t, 260)
ok = s == 200
if ok:
    try:
        rows = json.loads(t)
        ok = len(rows) == 1 and str(rows[0].get("customer_id")) == "27"
    except Exception:  # noqa: BLE001
        ok = False
results.append(("order30_single_row_customer27", ok))

# 6) write via gateway -> denied (DB2Rest returns 401 Authorization failure when role unmatched)
s, t = call("POST", "/v1/rdbms/db/orders", key=API_KEY, body={"customer_id": 1})
show("POST orders", s, t)
results.append(("post_denied", s in (401, 403)))

# 7) DELETE via gateway -> denied
s, t = call("DELETE", "/v1/rdbms/db/order_details?filter=id==30", key=API_KEY)
show("DELETE order_details", s, t)
results.append(("delete_denied", s in (401, 403)))

# 8) app-db table unreachable: users exists only in skilltailor, not in northwind metadata
s, t = call("GET", "/v1/rdbms/db/users?limit=1", key=API_KEY)
show("GET users(app table)", s, t)
results.append(("app_table_unreachable", s >= 400))

# 9) explicit schema-prefixed app-db access -> denied
s, t = call("GET", "/v1/rdbms/db/skilltailor.users?limit=1", key=API_KEY)
show("GET skilltailor.users", s, t)
results.append(("app_schema_prefixed_unreachable", s >= 400))

# 10) no open directory listing at collection root
s, t = call("GET", "/v1/rdbms/db/", key=API_KEY)
show("GET /v1/rdbms/db/", s, t)
results.append(("no_open_directory_listing", s != 200 or not t.lstrip().startswith("[")))

print()
all_ok = True
for name, ok in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    all_ok = all_ok and ok
print("RESULT:", "PASS" if all_ok else "FAIL")
raise SystemExit(0 if all_ok else 1)
