"""Pure checks for the corpus-clinic seed plan (plan 05-08, A2, A9). No gateway, no Docker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.corpus_content import CATALOG_SEED
from scripts.seed_corpus_clinics import ExistingCatalog, SeedError, plan_seed
from services.knowledge.chunking import load_token_counter
from services.knowledge.records import check_name_field

MANIFEST = json.loads((Path(__file__).resolve().parents[2] / "data" / "corpus" / "manifest.json").read_text())
CLINICS: dict[str, str] = MANIFEST["clinics"]


def _full_catalog() -> ExistingCatalog:
    """A catalog that already holds every seed item, with fake ids."""
    clinics: dict[str, list[str]] = {}
    departments: dict[tuple[str, str], list[str]] = {}
    providers: dict[tuple[str, str], list[str]] = {}
    templates: dict[str, list[tuple[int, str, str]]] = {}
    for slug, roster in CATALOG_SEED.items():
        clinic_id = f"clinic-{slug}"
        clinics[CLINICS[slug]] = [clinic_id]
        for department in roster.departments:
            department_id = f"dept-{slug}-{department.name}"
            departments[(clinic_id, department.name)] = [department_id]
            for provider in department.providers:
                provider_id = f"prov-{slug}-{provider.full_name}"
                providers[(department_id, provider.full_name)] = [provider_id]
                templates[provider_id] = list(provider.weekly)
    return ExistingCatalog(clinics=clinics, departments=departments, providers=providers, templates=templates)


def test_an_empty_catalog_creates_every_seed_item() -> None:
    actions = plan_seed(ExistingCatalog(), CLINICS, CATALOG_SEED)
    kinds = [a.kind for a in actions]
    departments = sum(len(r.departments) for r in CATALOG_SEED.values())
    providers = sum(len(d.providers) for r in CATALOG_SEED.values() for d in r.departments)
    templates = sum(len(p.weekly) for r in CATALOG_SEED.values() for d in r.departments for p in d.providers)
    assert kinds.count("clinic") == len(CATALOG_SEED) == 2
    assert kinds.count("department") == departments
    assert kinds.count("provider") == providers
    assert kinds.count("template") == templates


def test_parents_come_before_their_children() -> None:
    actions = plan_seed(ExistingCatalog(), CLINICS, CATALOG_SEED)
    seen: set[tuple[str, ...]] = set()
    for action in actions:
        if action.kind == "department":
            assert ("clinic", action.clinic_slug) in seen
        elif action.kind == "provider":
            assert ("department", action.clinic_slug, action.department or "") in seen
        elif action.kind == "template":
            assert ("provider", action.clinic_slug, action.department or "", action.provider or "") in seen
        seen.add(
            (action.kind, action.clinic_slug)
            if action.kind == "clinic"
            else (action.kind, action.clinic_slug, action.department or "")
            if action.kind == "department"
            else (action.kind, action.clinic_slug, action.department or "", action.provider or "")
        )


def test_a_catalog_that_already_has_everything_creates_nothing() -> None:
    assert plan_seed(_full_catalog(), CLINICS, CATALOG_SEED) == []


def test_only_the_missing_template_is_created() -> None:
    existing = _full_catalog()
    slug = "clinic-a"
    provider = CATALOG_SEED[slug].departments[0].providers[0]
    provider_id = f"prov-{slug}-{provider.full_name}"
    existing.templates[provider_id] = list(provider.weekly)[:-1]  # type: ignore[index]
    actions = plan_seed(existing, CLINICS, CATALOG_SEED)
    assert len(actions) == 1
    assert actions[0].kind == "template"
    assert actions[0].window == provider.weekly[-1]


def test_duplicate_active_clinic_names_raise_and_name_the_slug() -> None:
    existing = _full_catalog()
    existing.clinics = {**existing.clinics, CLINICS["clinic-b"]: ["one", "two"]}  # type: ignore[dict-item]
    with pytest.raises(SeedError, match="clinic-b"):
        plan_seed(existing, CLINICS, CATALOG_SEED)


def test_every_seed_name_passes_the_name_bounds() -> None:
    count_tokens = load_token_counter()
    names: list[tuple[str, str]] = [(name, "clinic") for name in CLINICS.values()]
    for roster in CATALOG_SEED.values():
        for department in roster.departments:
            names.append((department.name, "department"))
            for provider in department.providers:
                names.append((provider.full_name, "provider"))
                names.extend((specialty, "provider") for specialty in provider.specialties)
    for value, entity in names:
        assert check_name_field(value, entity=entity, entity_id="seed", field="name", count_tokens=count_tokens) == value
