"""Shared types, errors and validators."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str = ""):
        super().__init__(message or code)
        self.status_code = status_code
        self.code = code
        self.message = message or code


@dataclass(frozen=True)
class Caller:
    role: str  # feed | scanner | ops | team
    team_id: Optional[str] = None

    @property
    def scope(self) -> str:
        return f"team:{self.team_id}" if self.role == "team" else self.role


_VER = re.compile(r"^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$")
PKG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def bad(msg: str) -> ApiError:
    return ApiError(422, "validation_failed", msg)


def parse_version(v: Any) -> tuple:
    if not isinstance(v, str):
        raise bad("version must be a string")
    m = _VER.fullmatch(v)
    if not m:
        raise bad(f"invalid version {v!r}")
    return tuple(int(x) for x in m.groups())


def fmt_version(t: tuple) -> str:
    return "%d.%d.%d" % t


def is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def req_int(body: dict, key: str, lo: int, hi: Optional[int] = None) -> int:
    v = body.get(key)
    if not is_int(v) or v < lo or (hi is not None and v > hi):
        raise bad(f"{key} must be an integer in range")
    return v


def req_obj(v: Any, required: set, optional: set = frozenset(), what: str = "body") -> dict:
    if not isinstance(v, dict):
        raise bad(f"{what} must be an object")
    keys = set(v)
    if keys - required - set(optional):
        raise bad(f"unknown field in {what}")
    if required - keys:
        raise bad(f"missing field in {what}")
    return v


def req_pkg(v: Any) -> str:
    if not isinstance(v, str) or not PKG_RE.fullmatch(v):
        raise bad("invalid package name")
    return v


def req_id(v: Any, what: str = "id") -> str:
    if not isinstance(v, str) or not ID_RE.fullmatch(v):
        raise bad(f"invalid {what}")
    return v


def req_windows(v: Any) -> list:
    if not isinstance(v, list) or not v or any(not is_int(x) or x < 0 or x > 6 for x in v) or len(set(v)) != len(v):
        raise bad("windows must be a non-empty list of distinct integers 0..6")
    return list(v)


def req_criticality(v: Any) -> int:
    if not is_int(v) or v < 1 or v > 5:
        raise bad("criticality must be an integer 1..5")
    return v


def fix_by_offset(severity: int) -> int:
    if severity >= 90:
        return 7
    if severity >= 70:
        return 30
    if severity >= 40:
        return 90
    return 180


def req_eco(body: dict) -> str:
    from .versions import ECOSYSTEMS
    e = body.get("ecosystem", "plain")
    if e not in ECOSYSTEMS:
        raise bad("unknown ecosystem")
    return e
