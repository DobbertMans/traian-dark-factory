"""Per-ecosystem version parsing and ordering (Stage 2).

parse(ecosystem, text) -> sort key (raises models.ApiError 422 when invalid).
Keys are plain Python tuples; two versions of one ecosystem compare exactly as their
keys compare, and "the same version" means equal keys.
"""
from __future__ import annotations

import re

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
N = r"(?:0|[1-9][0-9]{0,8})"
_PLAIN = re.compile(rf"^({N})\.({N})\.({N})$")
_IDENT = r"[0-9A-Za-z-]+"
_WREN = re.compile(rf"^({N})\.({N})\.({N})(?:-({_IDENT}(?:\.{_IDENT})*))?(?:\+({_IDENT}(?:\.{_IDENT})*))?$")
_HERON = re.compile(rf"^(?:({N})!)?({N}(?:\.{N}){{0,4}})(?:(a|b|rc)({N})|\.(post|dev)({N}))?$")
_CRANE = re.compile(rf"^(?:({N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?$")
_NUMERIC = re.compile(r"^[0-9]+$")
_RUNS = re.compile(r"([^0-9]*)([0-9]*)")
_HERON_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}
_CRANE_PAD = 70


def _bad(text):
    from .models import bad
    return bad(f"invalid version {text!r}")


def _plain(t):
    m = _PLAIN.fullmatch(t)
    if not m:
        raise _bad(t)
    return tuple(int(x) for x in m.groups())


def _wren(t):
    m = _WREN.fullmatch(t)
    if not m:
        raise _bad(t)
    core = tuple(int(x) for x in m.groups()[:3])
    pre = m.group(4)
    if pre is None:
        return core + ((1,),)
    ids = []
    for ident in pre.split("."):
        if _NUMERIC.fullmatch(ident):
            if not re.fullmatch(N, ident):
                raise _bad(t)
            ids.append((1, int(ident), ""))
        else:
            ids.append((0, 0, ident))
    return core + ((0,) + tuple(ids),)


def _heron(t):
    m = _HERON.fullmatch(t)
    if not m:
        raise _bad(t)
    epoch = int(m.group(1) or 0)
    rel = [int(x) for x in m.group(2).split(".")]
    rel += [0] * (5 - len(rel))
    kind = m.group(3) or m.group(5)
    num = int(m.group(4) or m.group(6) or 0)
    return (epoch, tuple(rel), _HERON_RANK[kind], num)


def _char(c):
    if c == "~":
        return 1
    if c.isalpha():
        return 3 + ord(c)
    return 200 if c == "." else 201


def _crane_part(s):
    pairs = []
    pos = 0
    while pos < len(s):
        m = _RUNS.match(s, pos)
        nd, dg = m.group(1), m.group(2)
        if len(dg) > 9:
            raise ValueError
        pairs.append((tuple(_char(c) for c in nd) + (2,), int(dg) if dg else 0))
        pos = m.end()
    if len(pairs) > _CRANE_PAD:
        raise ValueError
    pairs += [((2,), 0)] * (_CRANE_PAD - len(pairs))
    return tuple(pairs)


def _crane(t):
    m = _CRANE.fullmatch(t)
    if not m:
        raise _bad(t)
    try:
        return (int(m.group(1) or 0), _crane_part(m.group(2)), _crane_part(m.group(3) or "0"))
    except ValueError:
        raise _bad(t)


_PARSERS = {"plain": _plain, "wren": _wren, "heron": _heron, "crane": _crane}


def parse(ecosystem: str, text) -> tuple:
    if not isinstance(text, str) or len(text) > 64:
        raise _bad(text)
    return _PARSERS[ecosystem](text)
