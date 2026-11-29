"""The rules engine: pure functions over answers (PRD section 9)."""
import pytest

from bank_saathi.engine import assess, derive_path, derive_route, prune


def A(kb, **slots):
    slots.setdefault("entry_ok", "yes")
    return assess(kb, slots)


def test_path_and_route_for_each_entry(kb):
    assert derive_path({"entry": "nominee", "nominee_registered": "yes"}) == "nominee"
    assert derive_path({"entry": "joint", "survivorship": "yes"}) == "nominee"
    assert derive_path({"entry": "joint", "survivorship": "no", "nominee_registered": "no"}) == "heir"
    assert derive_path({"entry": "joint", "survivorship": "no", "nominee_registered": "yes"}) == "joint_nominee"
    assert derive_path({"entry": "heir", "nominee_registered": "no", "joint_account": "no"}) == "heir"
    assert derive_path({"entry": "heir", "nominee_registered": "no", "joint_account": "yes", "survivorship": "yes"}) == "nominee"
    assert derive_route({"entry": "nominee", "nominee_registered": "yes", "dispute": "no"}) == "nominee"
    assert derive_route({"entry": "nominee", "nominee_registered": "yes", "dispute": "yes"}) is None


def test_question_order_for_a_nominee(kb):
    a = A(kb, entry="nominee", bank="SBI")
    assert a.missing == ["nominee_registered"]
    assert A(kb, entry="nominee", bank="SBI", nominee_registered="yes").missing == ["dispute"]


def test_a_will_is_never_asked_on_the_nominee_or_joint_path(kb):
    for slots in ({"entry": "nominee", "bank": "SBI", "nominee_registered": "yes"},
                  {"entry": "joint", "bank": "SBI", "survivorship": "yes"}):
        assert "will_exists" not in A(kb, **slots).missing
        done = A(kb, dispute="no", **slots)
        assert done.outcome == "nominee" and len(done.documents) == 3


def test_joint_starts_at_q_j1_and_a_nominee_without_survivorship_is_amber(kb):
    assert A(kb, entry="joint", bank="SBI").missing == ["survivorship"]
    assert A(kb, entry="joint", bank="SBI", survivorship="no").missing == ["nominee_registered"]
    a = A(kb, entry="joint", bank="SBI", survivorship="no", nominee_registered="yes")
    assert a.status == "amber" and a.handoff_atom == "amber.joint_nominee" and not a.outcome
    a = A(kb, entry="joint", bank="SBI", survivorship="no", nominee_registered="no")
    assert a.missing == ["dispute"]


def test_no_nominee_asks_about_a_joint_account(kb):
    assert A(kb, entry="heir", bank="SBI", nominee_registered="no").missing == ["joint_account"]
    assert A(kb, entry="heir", bank="SBI", nominee_registered="no", joint_account="yes").missing == ["survivorship"]
    assert A(kb, entry="heir", bank="SBI", nominee_registered="no", joint_account="no").missing == ["dispute"]


def test_legal_heir_questions_come_in_order_dispute_will_amount(kb):
    base = dict(entry="heir", bank="SBI", nominee_registered="no", joint_account="no")
    assert A(kb, **base, dispute="no").missing == ["will_exists"]
    assert A(kb, **base, dispute="no", will_exists="no").missing == ["amount_under_limit"]
    done = A(kb, **base, dispute="no", will_exists="no", amount_under_limit="yes")
    assert done.outcome == "heir_small" and len(done.documents) == 6
    assert done.forms == ["F2", "F3", "F4", "F5"]


@pytest.mark.parametrize("extra,atom", [
    ({"dispute": "yes"}, "handoff.dispute"),
    ({"dispute": "no", "will_exists": "yes"}, "handoff.will"),
    ({"dispute": "no", "will_exists": "no", "amount_under_limit": "no"}, "handoff.large"),
])
def test_heir_hand_offs_are_red(kb, extra, atom):
    a = A(kb, entry="heir", bank="SBI", nominee_registered="no", joint_account="no", **extra)
    assert a.status == "red" and a.handoff_atom == atom and not a.outcome


def test_dispute_on_the_nominee_route_is_red(kb):
    a = A(kb, entry="nominee", bank="SBI", nominee_registered="yes", dispute="yes")
    assert a.status == "red" and a.handoff_atom == "handoff.dispute"


def test_not_sure_twice_is_amber(kb):
    a = assess(kb, {"entry": "nominee", "entry_ok": "yes", "bank": "SBI"}, unsure={"nominee_registered": 2})
    assert a.status == "amber" and a.handoff_atom == "amber.unsure"
    assert assess(kb, {"entry": "nominee", "entry_ok": "yes", "bank": "SBI"}, unsure={"nominee_registered": 1}).status is None


def test_bank_decides_only_the_status_colour(kb):
    sbi = A(kb, entry="nominee", bank="SBI", nominee_registered="yes", dispute="no")
    other = A(kb, entry="nominee", bank="other", nominee_registered="yes", dispute="no")
    assert sbi.status == "green" and other.status == "blue"
    assert sbi.documents == other.documents and sbi.forms == other.forms == ["F1"]
    kb.sbi_green = False
    try:
        assert A(kb, entry="nominee", bank="SBI", nominee_registered="yes", dispute="no").status == "blue"
    finally:
        kb.sbi_green = True


def test_changing_an_answer_drops_questions_that_no_longer_apply(kb):
    slots = {"entry": "heir", "entry_ok": "yes", "bank": "SBI", "nominee_registered": "no", "joint_account": "no",
             "dispute": "no", "will_exists": "no", "amount_under_limit": "yes"}
    slots["nominee_registered"] = "yes"
    prune(kb, slots)
    assert "will_exists" not in slots and "amount_under_limit" not in slots and "joint_account" not in slots
