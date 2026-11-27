"""Patient create and update never let a raw database error escape (CR-02).

asyncpg can put the offending argument value in its own message, which
`hide_parameters` does not hide, so Patient's create and update routes turn any
SQLAlchemyError into a generic 500 raised `from None` and log only the exception class
name. Route functions are called directly with stubs; every value is a harmless sentinel.
"""

from __future__ import annotations

import traceback
import uuid
from datetime import date
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError, IntegrityError

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.patient.api import patients
from services.patient.domain.schemas import PatientUpdate

SENTINEL = "CR02-SENTINEL-NOT-PHI"
CLINIC_ID = uuid.uuid4()


class _FakeDb:
    def __init__(self) -> None:
        self.rollbacks = 0

    async def rollback(self) -> None:
        self.rollbacks += 1


class _RecordingLog:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, level: str):
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((level, args, kwargs))

        return record


def _admin() -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=str(uuid.uuid4()), role=Role.ADMIN, clinic_id=None, jti="jti", raw_token="token"
    )


def _integrity_error() -> IntegrityError:
    return IntegrityError(
        "INSERT INTO patients (full_name) VALUES ($1)",
        {"full_name": SENTINEL},
        Exception(f"null value in column, value {SENTINEL}"),
    )


def _dbapi_error() -> DBAPIError:
    return DBAPIError(
        "INSERT INTO patients (full_name) VALUES ($1)",
        {"full_name": SENTINEL},
        Exception(f"invalid input for query argument $1: {SENTINEL}"),
    )


ERROR_FACTORIES = [_integrity_error, _dbapi_error]


@pytest.fixture
def recording_log(monkeypatch: pytest.MonkeyPatch) -> _RecordingLog:
    recorder = _RecordingLog()
    monkeypatch.setattr(patients, "log", recorder)

    async def no_op(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(patients, "_validate_references_or_refuse", no_op)
    monkeypatch.setattr(patients, "_audit_create_refused", no_op)
    return recorder


def _payload(user_id: uuid.UUID | None = None) -> patients.PatientCreate:
    return patients.PatientCreate(
        clinic_id=CLINIC_ID, full_name="Synthetic Person", date_of_birth=date(1990, 1, 1), user_id=user_id
    )


def _assert_generic_and_clean(
    caught: pytest.ExceptionInfo[HTTPException],
    raised: Exception,
    db: _FakeDb,
    recorder: _RecordingLog,
) -> None:
    assert SENTINEL in str(raised), "control: the stubbed database error does carry the sentinel"
    assert caught.value.status_code == 500
    assert caught.value.detail == "internal server error"
    assert caught.value.__suppress_context__ is True
    exposed = "\n".join(
        [
            repr(caught.value),
            str(caught.value.detail),
            "".join(traceback.format_exception(caught.value)),
            repr(recorder.calls),
        ]
    )
    assert SENTINEL not in exposed
    error_types = [kwargs.get("error_type") for _, _, kwargs in recorder.calls]
    assert type(raised).__name__ in error_types
    assert db.rollbacks == 1


@pytest.mark.parametrize("factory", ERROR_FACTORIES)
async def test_create_patient_database_error_is_a_generic_500(
    monkeypatch: pytest.MonkeyPatch, recording_log: _RecordingLog, factory
) -> None:
    raised = factory()

    async def failing_create(*args: Any, **kwargs: Any):
        raise raised

    monkeypatch.setattr(patients.patient_repo, "create_patient", failing_create)
    db = _FakeDb()

    with pytest.raises(HTTPException) as caught:
        await patients.create_patient(_payload(), _admin(), db, None, None)

    _assert_generic_and_clean(caught, raised, db, recording_log)


@pytest.mark.parametrize("factory", ERROR_FACTORIES)
async def test_update_patient_database_error_is_a_generic_500(
    monkeypatch: pytest.MonkeyPatch, recording_log: _RecordingLog, factory
) -> None:
    raised = factory()

    async def failing_update(*args: Any, **kwargs: Any):
        raise raised

    monkeypatch.setattr(patients.patient_repo, "update_patient", failing_update)
    db = _FakeDb()

    with pytest.raises(HTTPException) as caught:
        await patients.update_patient(
            uuid.uuid4(), CLINIC_ID, PatientUpdate(full_name="Synthetic Person"), _admin(), db, None
        )

    _assert_generic_and_clean(caught, raised, db, recording_log)


async def test_create_patient_with_a_racing_user_id_is_still_a_409(
    monkeypatch: pytest.MonkeyPatch, recording_log: _RecordingLog
) -> None:
    async def failing_create(*args: Any, **kwargs: Any):
        raise _integrity_error()

    monkeypatch.setattr(patients.patient_repo, "create_patient", failing_create)
    db = _FakeDb()

    with pytest.raises(HTTPException) as caught:
        await patients.create_patient(_payload(uuid.uuid4()), _admin(), db, None, None)

    assert caught.value.status_code == 409
    assert caught.value.detail == "account is already linked to a patient profile"
    assert db.rollbacks == 1
