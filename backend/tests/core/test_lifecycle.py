"""Lifecycle transition table (statement §9, CONTRACTS.md §6). Owner: Sagor."""

from __future__ import annotations

import pytest

from sardar.domain.errors import InvalidTransition, VerificationMissing
from sardar.domain.lifecycle import TRANSITIONS, check_transition
from sardar.domain.types import Status as S

LEGAL = [(src, dst) for src, dsts in TRANSITIONS.items() for dst in dsts]
ILLEGAL = [(src, dst) for src in S for dst in S if dst not in TRANSITIONS.get(src, ())]


def test_every_status_has_a_row():
    assert set(TRANSITIONS) == set(S)


@pytest.mark.parametrize(("src", "dst"), [p for p in LEGAL if p[1] is not S.RESOLVED])
def test_legal_transitions_pass(src, dst):
    check_transition(src, dst)


@pytest.mark.parametrize(("src", "dst"), ILLEGAL)
def test_illegal_transitions_name_current_status(src, dst):
    with pytest.raises(InvalidTransition) as err:
        check_transition(src, dst)
    assert src.value in err.value.detail


def test_cannot_skip_from_detected_to_resolved():
    with pytest.raises(InvalidTransition):
        check_transition(S.DETECTED, S.RESOLVED, has_verification=True, has_closure=True)


@pytest.mark.parametrize(("verified", "closed"), [(False, False), (True, False), (False, True)])
def test_resolved_needs_verification_and_closure(verified, closed):
    with pytest.raises(VerificationMissing):
        check_transition(S.VERIFYING, S.RESOLVED, has_verification=verified, has_closure=closed)


def test_resolved_with_verification_and_closure():
    check_transition(S.VERIFYING, S.RESOLVED, has_verification=True, has_closure=True)


def test_reopen_goes_back_to_attributing():
    check_transition(S.RESOLVED, S.ATTRIBUTING)
