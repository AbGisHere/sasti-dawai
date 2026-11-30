"""Data access for brand variants and Jan Aushadhi generics.

Interfaces:
  BrandRepository.get_exact(family_key) -> list[BrandVariant]   (all variants of a brand family)
  BrandRepository.all_names()            -> list[str]            (family keys, for fuzzy matching)
  GenericRepository.get_by_signature(sig) -> list[GenericProduct]

Backends:
  LocalJsonRepository  - data/seed/*.json (Phase 1, tests) or the compact build
                         file written by scripts/load_brands.py.
  DynamoDBRepository   - boto3; tables from env BRANDS_TABLE / GENERICS_TABLE.
                         Generics: pk=signature, sk=drug_code -> Query (never Scan).
                         Brands:   pk=family,    sk=vid       -> Query.
                         Fuzzy names: pk="__names__" chunk items -> one Query at cold start.

Nothing here logs medicine names.
"""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Optional

from pydantic import BaseModel, Field

from pipeline.models import GenericProduct, SaltComponent
from pipeline.normalise import (
    apply_implied_release,
    make_component,
    normalise_form,
    parse_brand,
    try_signature,
)

ROOT = Path(__file__).resolve().parent.parent
SEED_DIR = ROOT / "data" / "seed"
NAMES_PK = "__names__"


class BrandVariant(BaseModel):
    """One brand product variant (one row per strength/combination/form)."""
    brand: str                                   # display name, e.g. "Telma-H Tablet"
    form: str                                    # canonical form
    components: list[SaltComponent]
    price: Optional[float] = None                # INR per pack
    pack_size: Optional[int] = None
    manufacturer: Optional[str] = None
    discontinued: bool = False
    flags: list[str] = Field(default_factory=list)   # "truncated", "name_mismatch": never trust fully
    family: str = ""
    numbers: tuple[float, ...] = ()

    def model_post_init(self, __context: Any) -> None:
        self.form = apply_implied_release(self.components, self.form)
        key = parse_brand(self.brand)
        if not self.family:
            self.family = key.family
        if not self.numbers:
            self.numbers = key.numbers

    @property
    def unit_price(self) -> Optional[float]:
        if self.price is None or not self.pack_size:
            return None
        return self.price / self.pack_size


# --------------------------------------------------------------------------- #
# Interfaces
# --------------------------------------------------------------------------- #
class BrandRepository(ABC):
    _fuzzy_index: Optional[dict] = None

    @abstractmethod
    def get_exact(self, normalised_brand: str) -> list[BrandVariant]:
        """All variants whose family key equals `normalised_brand`."""

    @abstractmethod
    def all_names(self) -> list[str]:
        """All family keys (loaded once, cached)."""

    def fuzzy_index(self) -> dict[tuple[int, tuple[str, ...]], list[str]]:
        """{(token_count, tokens[1:]) -> [first tokens]} built once from all_names()."""
        if self._fuzzy_index is None:
            idx: dict[tuple[int, tuple[str, ...]], list[str]] = defaultdict(list)
            for name in self.all_names():
                toks = name.split()
                if toks:
                    idx[(len(toks), tuple(toks[1:]))].append(toks[0])
            self._fuzzy_index = dict(idx)
        return self._fuzzy_index


class GenericRepository(ABC):
    @abstractmethod
    def get_by_signature(self, sig: str) -> list[GenericProduct]:
        """Generics whose composition signature equals `sig` exactly."""


# --------------------------------------------------------------------------- #
# Row conversion (shared by all backends and loaders)
# --------------------------------------------------------------------------- #
def _num(x: Any) -> Optional[float]:
    if x is None or x == "":
        return None
    if isinstance(x, Decimal):
        return float(x)
    return float(x)


def components_from_raw(raw: Iterable[Any]) -> list[SaltComponent]:
    """Accepts dicts {salt, strength | strength_value+strength_unit} or [salt, value, unit]."""
    out = []
    for c in raw:
        if isinstance(c, (list, tuple)):
            salt, value, unit = (list(c) + [None, None])[:3]
            out.append(make_component(salt, value=_num(value), unit=unit))
        elif "strength_value" in c or "strength_unit" in c:
            out.append(make_component(c["salt"], value=_num(c.get("strength_value")),
                                      unit=c.get("strength_unit")))
        else:
            out.append(make_component(c["salt"], strength_text=str(c.get("strength", ""))))
    return out


def _canon_form(form: str) -> str:
    return normalise_form(form or "")


def brand_from_dict(d: dict) -> BrandVariant:
    return BrandVariant(
        brand=d["brand"],
        form=_canon_form(d.get("form", "")),
        components=components_from_raw(d.get("components", [])),
        price=_num(d.get("price")),
        pack_size=int(d["pack_size"]) if d.get("pack_size") not in (None, "") else None,
        manufacturer=d.get("manufacturer"),
        discontinued=bool(d.get("discontinued", False)),
        flags=list(d.get("flags", [])),
    )


def brand_from_compact(row: list) -> BrandVariant:
    """[brand, form, [[salt, value, unit], ...], price, pack_size, flags_str]  (build format)."""
    brand, form, comps, price, pack, flags = (list(row) + [None] * 6)[:6]
    flag_list = [f for f in (flags or "").split(",") if f]
    return BrandVariant(
        brand=brand, form=form or "", components=components_from_raw(comps or []),
        price=_num(price), pack_size=int(pack) if pack else None,
        discontinued="discontinued" in flag_list,
        flags=[f for f in flag_list if f != "discontinued"],
    )


def generic_from_dict(d: dict) -> GenericProduct:
    comps = components_from_raw(d.get("components", []))
    return GenericProduct(
        drug_code=str(d["drug_code"]),
        name=d["name"],
        components=comps,
        form=apply_implied_release(comps, _canon_form(d.get("form", ""))),
        mrp=_num(d.get("mrp")),
        pack_size=int(d["pack_size"]) if d.get("pack_size") not in (None, "") else None,
    )


def generic_signature(g: GenericProduct) -> Optional[str]:
    return try_signature(g.components, g.form)


# --------------------------------------------------------------------------- #
# Local JSON backend
# --------------------------------------------------------------------------- #
def _items(data: Any, key: str) -> list:
    if isinstance(data, list):
        return data
    return list(data.get(key, data.get("items", [])))


class LocalJsonRepository(BrandRepository, GenericRepository):
    """Reads data/seed/brands.json + generics.json (or explicit paths / in-memory rows).

    Brand file formats accepted:
      seed:    {"brands": [ {brand, form, components, price, pack_size, ...}, ... ]}
      build:   {"families": {family: [compact rows]}}   (scripts/load_brands.py output)
    """

    def __init__(self, brands_path: Optional[Path | str] = None,
                 generics_path: Optional[Path | str] = None,
                 brands: Optional[list[dict]] = None,
                 generics: Optional[list[dict]] = None):
        self._families: dict[str, list] = defaultdict(list)   # family -> raw rows (lazy convert)
        self._compact = False
        self._by_sig: dict[str, list[GenericProduct]] = defaultdict(list)

        if brands is None:
            bp = Path(brands_path) if brands_path else SEED_DIR / "brands.json"
            data = json.loads(bp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "families" in data:
                self._compact = True
                self._families = defaultdict(list, data["families"])
            else:
                brands = _items(data, "brands")
        if brands is not None:
            for d in brands:
                v = brand_from_dict(d)
                self._families[v.family].append(v)

        if generics is None:
            gp = Path(generics_path) if generics_path else SEED_DIR / "generics.json"
            generics = _items(json.loads(gp.read_text(encoding="utf-8")), "generics")
        for d in generics:
            g = generic_from_dict(d)
            sig = generic_signature(g)
            if sig:                      # unsignable generics can never be offered
                self._by_sig[sig].append(g)
        self._names = sorted(self._families)

    def get_exact(self, normalised_brand: str) -> list[BrandVariant]:
        rows = self._families.get(normalised_brand, [])
        if self._compact:
            return [brand_from_compact(r) for r in rows]
        return list(rows)

    def all_names(self) -> list[str]:
        return self._names

    def get_by_signature(self, sig: str) -> list[GenericProduct]:
        return list(self._by_sig.get(sig, []))


# --------------------------------------------------------------------------- #
# DynamoDB backend (not exercised live in Phase 1)
# --------------------------------------------------------------------------- #
def to_dynamo(value: Any) -> Any:
    """float -> Decimal(str(x)) recursively (boto3 rejects floats)."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamo(v) for k, v in value.items() if v is not None}
    if isinstance(value, (list, tuple)):
        return [to_dynamo(v) for v in value]
    return value


def from_dynamo(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamo(v) for v in value]
    return value


class DynamoDBRepository(BrandRepository, GenericRepository):
    def __init__(self, brands_table: Optional[str] = None, generics_table: Optional[str] = None,
                 resource: Any = None):
        if resource is None:
            import boto3  # lazy: keeps tests and local runs free of AWS
            resource = boto3.resource("dynamodb")
        self._brands = resource.Table(brands_table or os.environ["BRANDS_TABLE"])
        self._generics = resource.Table(generics_table or os.environ["GENERICS_TABLE"])
        self._names: Optional[list[str]] = None

    def _query_all(self, table: Any, pk_name: str, pk_value: str) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        items: list[dict] = []
        kwargs: dict[str, Any] = {"KeyConditionExpression": Key(pk_name).eq(pk_value)}
        while True:
            resp = table.query(**kwargs)
            items.extend(resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                return items
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    def get_exact(self, normalised_brand: str) -> list[BrandVariant]:
        if not normalised_brand or normalised_brand == NAMES_PK:
            return []
        return [brand_from_dict(from_dynamo(i))
                for i in self._query_all(self._brands, "family", normalised_brand)]

    def all_names(self) -> list[str]:
        if self._names is None:      # once per container (cold start)
            names: list[str] = []
            for item in self._query_all(self._brands, "family", NAMES_PK):
                names.extend(item.get("names", []))
            self._names = sorted(set(names))
        return self._names

    def get_by_signature(self, sig: str) -> list[GenericProduct]:
        return [generic_from_dict(from_dynamo(i))
                for i in self._query_all(self._generics, "signature", sig)]


def get_repository() -> LocalJsonRepository | DynamoDBRepository:
    """DynamoDB when table env vars are set, otherwise local seed JSON."""
    if os.environ.get("BRANDS_TABLE") and os.environ.get("GENERICS_TABLE"):
        return DynamoDBRepository()
    return LocalJsonRepository(
        brands_path=os.environ.get("BRANDS_JSON") or None,
        generics_path=os.environ.get("GENERICS_JSON") or None,
    )
