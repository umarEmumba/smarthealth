"""Knowledge must never reach the Patient service (D-16, KNW-04, T-04-29).

Two static guards, each with a positive control so a broken check cannot pass vacuously:

1. `scan_patient_references(package_dir)` walks every .py file under a package with `ast` and
   reports the identifier `patient_service_url`, any string constant naming a Patient route
   (`/internal/patients`, `/api/patients`), any class whose name contains "Patient" and any
   import of the patient service. Docstrings and comments are not scanned (they may explain
   why Patient is not called). The scan covers usage, not inherited fields (RESEARCH Pitfall 10);
   the settings check below covers inherited fields.
2. `patient_settings_fields(settings_cls)` lists every entry of `model_fields` (Pydantic includes
   inherited fields) whose name or validation alias contains "patient". `KnowledgeSettings` must
   have none, with an empty allow-list, and must subclass `PlatformSettings` and not
   `SharedSettings` (the 04-06 decision that removes the field at its source).

The Compose-level and token-audience checks live in 04-08's tests.
"""

from __future__ import annotations

import ast
from pathlib import Path

from libs.config import PlatformSettings, SharedSettings
from services.analytics.config import AnalyticsSettings
from services.knowledge.config import KnowledgeSettings
from tests.libs.test_service_isolation import (
    SERVICES_DIR,
    _CodeNames,
    _py_files,
    _service_of,
)

PATIENT_SETTING = "patient_service_url"
PATIENT_ROUTE_MARKERS = ("/internal/patients", "/api/patients")


def _absolute_imports(tree: ast.AST) -> set[str]:
    """Dotted module names imported with absolute syntax (`from services import patient` included)."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


# The patient-shaped-string detector's error class (05-07, A16) names a KIND of text, not a Patient
# service client: it is not a reference to the Patient service and is the plan's mandated name.
DETECTOR_ERROR_CLASSES = frozenset({"PatientShapedTextError"})


def scan_patient_references(package_dir: Path) -> list[str]:
    """Every Patient reference in the live code of `package_dir`, as `path: description`."""
    findings: list[str] = []
    for path in _py_files(package_dir):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        visitor = _CodeNames()
        visitor.visit(tree)
        label = str(path.relative_to(package_dir.parent.parent))
        for name in visitor.names:
            if name == PATIENT_SETTING:
                findings.append(f"{label}: identifier {name}")
            elif any(marker in name for marker in PATIENT_ROUTE_MARKERS):
                findings.append(f"{label}: patient route string {name!r}")
        findings.extend(
            f"{label}: class {node.name}"
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            and "patient" in node.name.lower()
            and node.name not in DETECTOR_ERROR_CLASSES
        )
        findings.extend(
            f"{label}: imports {module}"
            for module in sorted(_absolute_imports(tree))
            if _service_of(module) == "patient"
        )
    return findings


def patient_settings_fields(settings_cls: type[PlatformSettings]) -> list[str]:
    """Sorted names of `model_fields` entries (inherited included) that mention patient."""
    return sorted(
        name
        for name, field in settings_cls.model_fields.items()
        if "patient" in name.lower() or "patient" in str(field.validation_alias).lower()
    )


def test_knowledge_has_no_patient_client() -> None:
    assert scan_patient_references(SERVICES_DIR / "knowledge") == []


def test_scanner_positive_control() -> None:
    """Scheduling does call Patient, so the scanner must find something there."""
    findings = scan_patient_references(SERVICES_DIR / "scheduling")
    assert findings, "the scanner found no Patient reference in services/scheduling"
    assert any(PATIENT_SETTING in finding for finding in findings)
    assert any("/internal/patients" in finding for finding in findings)


def test_scanner_flags_each_reference_kind(tmp_path: Path) -> None:
    """Each rule fires on a synthetic package, and docstrings stay out of scope."""
    package = tmp_path / "services" / "fake"
    package.mkdir(parents=True)
    (package / "bad.py").write_text(
        '"""Explains why patient_service_url is not used: /internal/patients."""\n'
        "from services.patient.config import settings\n"
        "class PatientClient:\n"
        "    url = settings.patient_service_url\n"
        "    path = '/api/patients/1'\n",
        encoding="utf-8",
    )
    (package / "clean.py").write_text('"""Mentions /api/patients only here."""\nX = 1\n', encoding="utf-8")
    findings = scan_patient_references(package)
    assert any("identifier patient_service_url" in f for f in findings)
    assert any("/api/patients/1" in f for f in findings)
    assert any("class PatientClient" in f for f in findings)
    assert any("imports services.patient" in f for f in findings)
    assert not any("clean.py" in f for f in findings)


def test_knowledge_settings_have_no_patient_url() -> None:
    assert patient_settings_fields(KnowledgeSettings) == []
    assert PATIENT_SETTING not in KnowledgeSettings.model_fields
    assert issubclass(KnowledgeSettings, PlatformSettings)
    assert not issubclass(KnowledgeSettings, SharedSettings)


def test_patient_settings_check_positive_control() -> None:
    """AnalyticsSettings inherits SharedSettings, so the helper must see the inherited field."""
    assert PATIENT_SETTING in patient_settings_fields(AnalyticsSettings)
    assert PATIENT_SETTING in SharedSettings.model_fields
