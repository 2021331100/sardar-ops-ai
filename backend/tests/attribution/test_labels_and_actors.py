import pytest

from sardar.domain.attribution.actors import actor_type
from sardar.domain.correlate.labels import (
    cluster_subset,
    normalise_service,
    resolve_known,
    same_entity,
)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("outbound|8080||ledger-service.payments.svc.cluster.local", "ledger-service"),
        ("outbound|8080|canary|ledger-service.payments.svc.cluster.local", "ledger-service"),
        ("ledger-service.payments.svc.cluster.local:8080", "ledger-service"),
        ("Ledger-Service", "ledger-service"),
        ("-", None),
        ("", None),
        (None, None),
    ],
)
def test_normalise_service(label, expected):
    assert normalise_service(label) == expected


def test_subset_is_read_from_cluster_name():
    assert cluster_subset("outbound|8080|canary|ledger-service.payments.svc.cluster.local") == "canary"
    assert cluster_subset("outbound|8080||ledger-service.payments.svc.cluster.local") is None


def test_near_identical_names_are_different_entities():
    assert not same_entity("fx-rates-service", "fx-rates-cache")
    assert not same_entity(
        "outbound|8080||fx-rates-service.platform.svc.cluster.local",
        "outbound|8080||fx-rates-cache.platform.svc.cluster.local",
    )
    assert same_entity("outbound|8080||fx-rates-cache.platform.svc.cluster.local", "fx-rates-cache")


def test_unknown_service_is_not_converted_to_a_known_one(load_fixture):
    known = [s["id"] for s in load_fixture("corrected/scenario-A.compact.json")["context"]["services"]]
    assert resolve_known("fx-rates-cache", known) == "fx-rates-cache"
    assert resolve_known("fx-rate-service", known) is None  # typo is reported unknown, not "fixed"


@pytest.mark.parametrize(
    ("actor", "expected"),
    [
        ("farhana.akter@kolapata.example", "human"),
        ("renovate[bot]", "bot"),
        ("ci-bot@kolapata.example", "bot"),
        ("cha-bagan-ops-bot@kolapata.example", "bot"),
        ("auto-sync", "bot"),
        ("self-heal", "bot"),
        ("system:serviceaccount:ops:cha-bagan-ops", "service_account"),
        ("unknown <dev@laptop.local>", "unknown"),
        ("TEAM-PLATFORM", "unknown"),
        ("ops-console", "unknown"),
        (None, "unknown"),
    ],
)
def test_actor_type(actor, expected):
    assert actor_type(actor) == expected
