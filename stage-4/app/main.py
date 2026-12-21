"""HTTP layer: auth, check ordering (§4), idempotency (§12), persistence, dispatch."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from fastapi import FastAPI, Request
import os

from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import mutations, queries
from .models import ApiError, Caller
from .storage import Store

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
store: Optional[Store] = None
EXPORT_FORMAT = "exposure-export-v4"
_SALT = "exposure-stage4-export"
V3_FORMAT, V3_SALT = "exposure-export-v3", "exposure-stage3-export"
V2_FORMAT, V2_SALT = "exposure-export-v2", "exposure-stage2-export"
# Documents exported by the stage-1 service (accepted by import, §Upgrades).
V1_FORMAT, V1_SALT = "exposure-export-v1", "exposure-stage1-export"


def get_store() -> Store:
    global store
    if store is None:
        store = Store()
    return store


@app.on_event("startup")
def _startup() -> None:
    get_store()


def err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


@app.exception_handler(ApiError)
async def _api_error(_: Request, e: ApiError):
    return err(e.status_code, e.code, e.message)


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, e: StarletteHTTPException):
    if e.status_code == 405:
        return err(405, "method_not_allowed", "method not allowed")
    return err(e.status_code, "not_found", "not found")


@app.exception_handler(Exception)
async def _internal(_: Request, e: Exception):
    return err(500, "internal", "internal error")


def authenticate(st: Store, request: Request, roles: tuple) -> Caller:
    h = request.headers.get("authorization", "")
    if not h.startswith("Bearer "):
        raise ApiError(401, "unauthenticated", "missing token")
    c = st.state.tokens.get(h[7:])
    if c is None:
        raise ApiError(401, "unauthenticated", "unknown token")
    caller = Caller(c[0], c[1])
    if caller.role not in roles:
        raise ApiError(403, "forbidden", "not allowed")
    return caller


async def read_json(request: Request) -> Any:
    raw = await request.body()
    try:
        return json.loads(raw)
    except Exception:
        raise ApiError(422, "validation_failed", "malformed JSON body")


def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


@app.get("/health")
async def health():
    get_store()
    return {"status": "ok"}


# ---------------- mutations ----------------
ROLES = {"tokens": ("ops",), "releases": ("feed",), "advisories": ("feed",), "exploited": ("feed",),
         "yanks": ("feed",), "freezes": ("team", "ops"), "acceptances": ("team", "ops"),
         "amendments": ("feed",), "withdrawal": ("feed",),
         "scans": ("scanner",), "changes": ("ops",), "plans": ("ops",)}


async def mutate(request: Request, op: str, path: dict) -> Response:
    body_raw = await request.body()
    st = get_store()
    with st.lock:
        s = st.state
        caller = authenticate(st, request, ROLES[op])
        if "deployment_id" in path and path["deployment_id"] not in s.deployments:
            raise ApiError(404, "not_found", "unknown deployment")
        if "advisory_id" in path and path["advisory_id"] not in s.advisories:
            raise ApiError(404, "not_found", "unknown advisory")
        try:
            body = json.loads(body_raw)
        except Exception:
            raise ApiError(422, "validation_failed", "malformed JSON body")
        validate, check, _ = mutations.OPS[op]
        if "advisory_id" in path:
            path = dict(path, ecosystem=s.advisories[path["advisory_id"]]["ecosystem"])
        args = validate(body, path)
        key = request.headers.get("idempotency-key")
        if key is None or not 1 <= len(key) <= 200:
            raise ApiError(422, "validation_failed", "missing or invalid Idempotency-Key")
        fp = request.url.path + "\n" + _canon(body)
        ikey = (caller.scope, key)
        prev = st.idem.get(ikey)
        if prev is not None:
            if prev["fp"] != fp:
                raise ApiError(409, "idempotency_key_reuse", "key reused with different request")
            return JSONResponse(prev["body"], status_code=prev["status"])
        try:
            if op == "scans":
                stale = args["day"] < s.max_day - 14 or args["day"] < s.min_scan_day
            else:
                stale = args["day"] < s.max_day
            if stale:
                raise ApiError(409, "stale_time", "day is before the highest accepted day")
            if op in ("freezes", "acceptances"):
                check(s, args, caller)
            else:
                check(s, args)
            if op == "plans":
                mutations.prepare_plans(s, args)
        except ApiError as e:
            resp = {"error": {"code": e.code, "message": e.message}}
            rec = {"fp": fp, "status": e.status_code, "body": resp}
            st.commit(None, idem=(ikey, rec))
            st.idem[ikey] = rec
            return JSONResponse(resp, status_code=e.status_code)
        entry = {"op": op, "args": args}
        # Apply in memory, then durably commit log entry + idempotent response in ONE
        # transaction before replying. If the commit fails, rebuild from disk.
        try:
            st.state, (status, resp) = mutations.apply_entry(s, entry)
            rec = {"fp": fp, "status": status, "body": resp}
            st.commit(entry, idem=(ikey, rec))
        except BaseException:
            st._load()
            raise
        st.idem[ikey] = rec
        return JSONResponse(resp, status_code=status)


@app.post("/tokens")
async def post_tokens(request: Request):
    return await mutate(request, "tokens", {})


@app.post("/releases")
async def post_releases(request: Request):
    return await mutate(request, "releases", {})


@app.post("/advisories")
async def post_advisories(request: Request):
    return await mutate(request, "advisories", {})


@app.post("/advisories/{advisory_id}/exploited")
async def post_exploited(request: Request, advisory_id: str):
    return await mutate(request, "exploited", {"advisory_id": advisory_id})


@app.post("/deployments/{deployment_id}/scans")
async def post_scans(request: Request, deployment_id: str):
    return await mutate(request, "scans", {"deployment_id": deployment_id})


@app.post("/deployments/{deployment_id}/changes")
async def post_changes(request: Request, deployment_id: str):
    return await mutate(request, "changes", {"deployment_id": deployment_id})


@app.post("/advisories/{advisory_id}/amendments")
async def post_amendments(request: Request, advisory_id: str):
    return await mutate(request, "amendments", {"advisory_id": advisory_id})


@app.post("/advisories/{advisory_id}/withdrawal")
async def post_withdrawal(request: Request, advisory_id: str):
    return await mutate(request, "withdrawal", {"advisory_id": advisory_id})


@app.post("/acceptances")
async def post_acceptances(request: Request):
    return await mutate(request, "acceptances", {})


@app.post("/yanks")
async def post_yanks(request: Request):
    return await mutate(request, "yanks", {})


@app.post("/freezes")
async def post_freezes(request: Request):
    return await mutate(request, "freezes", {})


@app.post("/plans")
async def post_plans(request: Request):
    return await mutate(request, "plans", {})


# ---------------- reads ----------------
@app.get("/deployments/{deployment_id}")
async def get_deployment(request: Request, deployment_id: str):
    st = get_store()
    with st.lock:
        c = authenticate(st, request, ("team", "ops"))
        return queries.get_deployment(st.state, c, deployment_id, request.query_params.get("as_of"))


@app.get("/advisories/{advisory_id}")
async def get_advisory(request: Request, advisory_id: str):
    st = get_store()
    with st.lock:
        c = authenticate(st, request, ("ops",))
        return queries.get_advisory(st.state, c, advisory_id)


@app.get("/exposures")
async def get_exposures(request: Request):
    st = get_store()
    q = request.query_params
    with st.lock:
        c = authenticate(st, request, ("team", "ops"))
        return queries.list_exposures(st.state, c, q.get("deployment_id"), q.get("limit"), q.get("after"),
                                      q.get("ecosystem"), q.get("as_of"), q.get("known"))


@app.get("/summary")
async def get_summary(request: Request):
    st = get_store()
    with st.lock:
        c = authenticate(st, request, ("ops",))
        return queries.get_summary(st.state, c, request.query_params.get("as_of"),
                                   request.query_params.get("known"))


# ---------------- dashboard ----------------
@app.get("/dashboard")
async def dashboard():
    from . import dashboard as dash
    return HTMLResponse(dash.render())


_STATIC = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(_STATIC):
    app.mount("/static", StaticFiles(directory=_STATIC), name="static")


# ---------------- test endpoints ----------------
@app.post("/_test/reset")
async def reset(request: Request):
    body = await read_json(request)
    args = mutations.validate_reset(body)
    st = get_store()
    with st.lock:
        entry = {"op": "reset", "args": args}
        st.commit(entry, reset=True)
        st.state, _ = mutations.apply_entry(st.state, entry)
        st.idem = {}
    return Response(status_code=204)


def _sig(log: list, idem: list, salt: str = _SALT) -> str:
    return hashlib.sha256((salt + _canon(log) + _canon(idem)).encode()).hexdigest()


@app.get("/_test/export")
async def export():
    st = get_store()
    with st.lock:
        log = st.entries()
        idem = sorted([s_, k, v] for (s_, k), v in st.idem.items())
    return JSONResponse({"format": EXPORT_FORMAT, "log": log, "idem": idem, "sig": _sig(log, idem)})


@app.post("/_test/import")
async def import_(request: Request):
    doc = await read_json(request)
    bad = ApiError(422, "validation_failed", "not an export of this service")
    salts = {EXPORT_FORMAT: _SALT, V3_FORMAT: V3_SALT, V2_FORMAT: V2_SALT, V1_FORMAT: V1_SALT}
    if not isinstance(doc, dict) or set(doc) != {"format", "log", "idem", "sig"} or doc.get("format") not in salts:
        raise bad
    log, idem = doc["log"], doc["idem"]
    if not isinstance(log, list) or not isinstance(idem, list) or doc["sig"] != _sig(log, idem, salts[doc["format"]]):
        raise bad
    if doc["format"] != EXPORT_FORMAT:
        # Older-stage export: continue the quarter; `as_of` may not reach before its last day.
        try:
            hi = mutations.replay(log).max_day
        except Exception:
            raise bad
        # v3: late scans and `known` may not reach before it; v2/v1 also floor `as_of` (stage 3).
        log = log + [{"op": "floor", "args": {"day": hi, "as_of": doc["format"] != V3_FORMAT, "late": True}}]
    try:
        state = mutations.replay(log)
        state.now()   # pre-build timelines within the import budget
        rows = {(s_, k): v for s_, k, v in idem}
    except Exception:
        raise bad
    st = get_store()
    with st.lock:
        st.commit(log, reset=True, idem_rows=rows)
        st.state, st.idem = state, rows
    return Response(status_code=204)
