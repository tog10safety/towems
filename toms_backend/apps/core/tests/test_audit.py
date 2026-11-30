"""A rejected audit row must not take the caller's work down with it."""

from __future__ import annotations

import pytest
from django.db import transaction

from apps.core import audit
from apps.ops.models import AuditLog

pytestmark = pytest.mark.django_db


def test_a_rejected_audit_write_does_not_discard_the_callers_work(monkeypatch):
    """PostgreSQL aborts the whole transaction after a failing statement.

    The audit helper promises it never raises to the caller, so its insert has
    to sit in its own savepoint; otherwise a too-wide action string rolls back
    the business rows the caller just wrote.
    """
    real_create = AuditLog.objects.create

    def broken(*args, **kwargs):
        raise RuntimeError("value too long for type character varying(40)")

    monkeypatch.setattr(AuditLog.objects, "create", broken)
    with transaction.atomic():
        assert (
            audit.log_action(
                actor=None,
                action="x" * 41,
                entity_type="audit_test",
                entity_id=1,
            )
            is None
        )
        monkeypatch.setattr(AuditLog.objects, "create", real_create)
        audit.log_action(
            actor=None,
            action="desktop_installer_token_issued",
            entity_type="audit_test",
            entity_id=2,
        )

    assert AuditLog.objects.filter(action="desktop_installer_token_issued").exists()
