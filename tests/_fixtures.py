"""Small in-memory fixtures for the composition / matcher guardrail tests (synthetic)."""
from __future__ import annotations

from pipeline.models import ExtractedMedicine
from pipeline.repository import LocalJsonRepository


def comp(*pairs):
    return [{"salt": s, "strength": st} for s, st in pairs]


def brand(name, form, components, price=100.0, pack=10, **kw):
    return dict(brand=name, form=form, components=components, price=price, pack_size=pack, **kw)


def generic(code, name, form, components, mrp=10.0, pack=10):
    return dict(drug_code=code, name=name, form=form, components=components, mrp=mrp, pack_size=pack)


def med(brand_name, strength="", form="tablet", confidence="high", **kw):
    return ExtractedMedicine(raw_text="synthetic", brand_name=brand_name, strength=strength,
                             form=form, confidence=confidence, **kw)


BRANDS = [
    brand("Telma 20 Tablet", "tablet", comp(("Telmisartan", "20mg"))),
    brand("Telma 40 Tablet", "tablet", comp(("Telmisartan", "40mg"))),
    brand("Telma 80 Tablet", "tablet", comp(("Telmisartan", "80mg"))),
    brand("Telma H Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Hydrochlorothiazide", "12.5mg"))),
    brand("Telma 80-H Tablet", "tablet", comp(("Telmisartan", "80mg"), ("Hydrochlorothiazide", "12.5mg"))),
    brand("Telma-AM Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Amlodipine", "5mg"))),
    brand("Glycomet 500 Tablet", "tablet", comp(("Metformin Hydrochloride", "500mg"))),
    brand("Glycomet 500 SR Tablet", "tablet_sr", comp(("Metformin Hydrochloride", "500mg"))),
    brand("Glycomet-GP 1 Tablet PR", "tablet_pr", comp(("Glimepiride", "1mg"), ("Metformin", "500mg"))),
    brand("Glycomet-GP 2 Tablet PR", "tablet_pr", comp(("Glimepiride", "2mg"), ("Metformin", "500mg"))),
    brand("Atorva 40 Tablet", "tablet", comp(("Atorvastatin Calcium", "40mg"))),
    brand("Thyronorm 50mcg Tablet", "tablet", comp(("Thyroxine", "50mcg"))),
    brand("Met XL 25 Tablet", "tablet_er", comp(("Metoprolol Succinate", "25mg"))),
    brand("Metolar 25 Tablet", "tablet", comp(("Metoprolol Tartrate", "25mg"))),
    brand("Telma-AM H 40 Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Amlodipine", "5mg")),
          flags=["truncated"]),
]

GENERICS = [
    generic("G-T40", "Telmisartan Tablets IP 40 mg", "tablet", comp(("Telmisartan", "40mg")), 12.4),
    generic("G-T20", "Telmisartan Tablets IP 20 mg", "tablet", comp(("Telmisartan", "20mg")), 8.0),
    generic("G-TH", "Telmisartan 40mg and Hydrochlorothiazide 12.5mg Tablets IP", "tablet",
            comp(("Telmisartan", "40mg"), ("Hydrochlorothiazide", "12.5mg")), 17.5),
    generic("G-M500", "Metformin Hydrochloride Tablets IP 500 mg", "tablet",
            comp(("Metformin Hydrochloride", "500mg")), 6.5),
    generic("G-A20", "Atorvastatin Tablets IP 20mg", "tablet", comp(("Atorvastatin", "20mg")), 15.0),
    generic("G-L50", "Thyroxine Sodium Tablets IP 0.05 mg", "tablet", comp(("Thyroxine Sodium", "0.05 mg")), 45.0),
    generic("G-MS25", "Metoprolol Tartrate Tablets IP 25 mg", "tablet_er",
            comp(("Metoprolol Tartrate", "25mg")), 5.0),   # deliberately wrong salt-form pairing
]


def repo(brands=None, generics=None) -> LocalJsonRepository:
    return LocalJsonRepository(brands=BRANDS if brands is None else brands,
                               generics=GENERICS if generics is None else generics)
