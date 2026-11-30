"""Brand-name suggestions while the user types (GET /suggest).

Uses the in-memory family-name list the repository already loads once per container
(`BrandRepository.all_names()`, sorted), so a keystroke never scans the database:

  1. prefix matches on the family key (bisect on the sorted list; whole-word matches
     such as "telma" -> "telma h" rank before run-on names such as "telmasar");
  2. only if that yields few families: rapidfuzz `fuzz.ratio` typo fallback;
  3. variants of the top few families are fetched with `get_exact` (one Query each on
     DynamoDB) and cached per container.

Nothing here logs the query or any medicine name.
"""
from __future__ import annotations

import bisect
import re
from typing import Any, Optional

from rapidfuzz import fuzz, process

from pipeline.normalise import parse_brand
from pipeline.repository import NAMES_PK, BrandRepository, BrandVariant, get_repository

MIN_QUERY_LEN = 2
MAX_QUERY_LEN = 80
DEFAULT_LIMIT = 8
MAX_LIMIT = 15

PER_FAMILY = 3            # variants shown per family, so "telma" lists Telma, Telma H, Telma AM ...
MAX_FAMILY_FETCH = 8      # families whose variants we load for one request
PREFIX_SCAN_CAP = 3000    # "a" matches ~19k names; ranking the first slice is plenty
FUZZY_MIN_LEN = 3
FUZZY_CUTOFF = 75
FUZZY_FAMILIES = 5
FUZZY_TRIGGER = 3         # run the typo fallback only when fewer prefix families than this
_CACHE_MAX = 2048

_repo: Optional[BrandRepository] = None
_variant_cache: dict[tuple[int, str], list[dict]] = {}


def _get_repo() -> BrandRepository:
    global _repo
    if _repo is None:
        _repo = get_repository()
    return _repo


def clamp_limit(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, n))


# --------------------------------------------------------------------------- #
def _fmt_num(x: float) -> str:
    return f"{x:g}"


def display_composition(v: BrandVariant) -> str:
    """'Telmisartan 40 mg + Hydrochlorothiazide 12.5 mg' from the dataset components."""
    parts = []
    for c in v.components:
        s = c.salt.title()
        if c.strength_value is not None:
            s += f" {_fmt_num(c.strength_value)}" + (f" {c.strength_unit}" if c.strength_unit else "")
        parts.append(s)
    return " + ".join(parts)


def _query_key(q: str) -> tuple[str, tuple[float, ...]]:
    """(family prefix, typed numbers). Falls back to the cleaned text when the query is
    only a form word being typed ('tab' -> brands starting 'tab')."""
    key = parse_brand(q)
    fam = key.family
    if not fam:
        fam = re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()
        if not re.search(r"[a-z]", fam):
            return "", ()
    return fam, key.numbers


def _number_rank(v: BrandVariant, typed: tuple[float, ...]) -> int:
    """0 = typed numbers equal the variant's; 1 = typed numbers are a digit-prefix; 2 = no info."""
    if not typed:
        return 2
    if v.numbers[:len(typed)] == typed:
        return 0
    if len(v.numbers) >= len(typed):
        head = list(zip(typed, v.numbers))
        *front, (t_last, v_last) = head
        if all(t == n for t, n in front) and _fmt_num(v_last).startswith(_fmt_num(t_last)):
            return 1
    return 2


def _family_rows(repo: BrandRepository, family: str) -> list[dict]:
    """Display rows for one family (deduped by brand), cached per container."""
    ck = (id(repo), family)
    hit = _variant_cache.get(ck)
    if hit is not None:
        return hit
    rows, seen = [], set()
    for v in repo.get_exact(family):
        bk = v.brand.strip().lower()
        if not bk or bk in seen:
            continue
        seen.add(bk)
        rows.append({"v": v, "flagged": bool(v.flags), "disc": v.discontinued})
    if len(_variant_cache) >= _CACHE_MAX:
        _variant_cache.clear()
    _variant_cache[ck] = rows
    return rows


def _prefix_families(names: list[str], qfam: str) -> list[str]:
    i = bisect.bisect_left(names, qfam)
    found = []
    while i < len(names) and len(found) < PREFIX_SCAN_CAP and names[i].startswith(qfam):
        if names[i] != NAMES_PK:
            found.append(names[i])
        i += 1
    # exact / whole-word extensions first ("telma" -> "telma h"), then run-ons, shorter first
    found.sort(key=lambda n: (not (n == qfam or n.startswith(qfam + " ")), len(n), n))
    return found



def suggest(q: str, limit: Any = DEFAULT_LIMIT, repo: Optional[BrandRepository] = None) -> list[dict]:
    q = (q or "").strip()[:MAX_QUERY_LEN]
    if len(q) < MIN_QUERY_LEN:
        return []
    limit = clamp_limit(limit)
    qfam, typed = _query_key(q)
    if not qfam:
        return []
    repo = repo or _get_repo()
    names = repo.all_names()

    families = _prefix_families(names, qfam)
    if len(families) < FUZZY_TRIGGER and len(qfam) >= FUZZY_MIN_LEN:
        have = set(families)
        hits = process.extract(qfam, names, scorer=fuzz.ratio, limit=FUZZY_FAMILIES + len(have) + 2,
                               score_cutoff=FUZZY_CUTOFF)
        families += [n for n, _s, _i in hits
                     if n not in have and len(n) >= FUZZY_MIN_LEN and n != NAMES_PK][:FUZZY_FAMILIES]

    clean: list[dict] = []     # marketed, unflagged
    other: list[dict] = []     # discontinued / flagged: shown only after the clean ones
    for fam in families[:MAX_FAMILY_FETCH]:
        rows = _family_rows(repo, fam)
        ranked = sorted(rows, key=lambda r: (r["flagged"] or r["disc"], _number_rank(r["v"], typed),
                                             r["v"].brand))
        for r in ranked[:PER_FAMILY]:
            v: BrandVariant = r["v"]
            item = {"brand": v.brand, "family": fam, "form": v.form}
            if not r["flagged"]:        # flagged rows (truncated / name mismatch) are never shown as fact
                comp = display_composition(v)
                if comp:
                    item["composition"] = comp
            (other if (r["flagged"] or r["disc"]) else clean).append(item)
        if len(clean) >= limit:
            break
    return (clean + other)[:limit]
