from bank_saathi.engine import assess, prune


def A(kb, slots, unsure=None, forced=None):
    return assess(kb, dict(slots), unsure, forced)


NOM = {"topic": "deposit", "bank": "SBI", "role": "nominee", "nominee_registered": "yes", "conflict": "none"}
HEIR = {"topic": "deposit", "bank": "SBI", "role": "heir", "nominee_exists": "no", "conflict": "none"}


def test_empty_asks_the_topic_first(kb):
    a = A(kb, {})
    assert a.missing[0] == "topic" and a.phase == "COLLECT" and a.status is None


def test_nominee_route_needs_only_three_documents(kb):
    a = A(kb, NOM)
    assert (a.outcome, a.status) == ("nominee", "green")
    required = [d for d in a.documents if not kb.atoms[d].optional]
    assert set(required) == {"doc.death_certificate", "doc.ovd", "doc.claim_form_nominee"}
    for absent in ("doc.indemnity_bond", "doc.heir_proof_small", "doc.claim_form_other"):
        assert absent not in a.documents
    assert "s.nominee_no_succession" in a.statements and "s.timeline_15d" in a.statements and a.forms == ["F1"]
    assert a.scripts == ["script.nominee"]


def test_a_family_dispute_does_not_stop_a_nominee(kb):
    assert A(kb, {**NOM, "conflict": "heirs_dispute"}).outcome == "nominee"


def test_a_court_order_hands_off(kb):
    a = A(kb, {**NOM, "conflict": "court_order"})
    assert (a.status, a.handoff_id, a.phase) == ("red", "H_COURT_ORDER", "HANDOFF")


def test_joint_account_with_survivorship_is_paid_like_a_nominee(kb):
    a = A(kb, {"topic": "deposit", "bank": "SBI", "role": "survivor", "survivorship": "yes", "conflict": "none"})
    assert a.outcome == "nominee" and "s.joint_survivor" in a.statements


def test_joint_account_without_survivorship_follows_the_heir_route(kb):
    base = {"topic": "deposit", "bank": "SBI", "role": "survivor", "survivorship": "no", "conflict": "none", "will_exists": "no"}
    assert A(kb, {**base, "amount_under_limit": "yes"}).outcome == "heir_small"


def test_heir_under_the_limit(kb):
    a = A(kb, {**HEIR, "will_exists": "no", "amount_under_limit": "yes"})
    assert a.outcome == "heir_small"
    for d in ("doc.claim_form_other", "doc.indemnity_bond", "doc.heir_proof_small"):
        assert d in a.documents
    assert "doc.surety_bond" not in a.documents and "s.heir_small_route" in a.statements
    assert a.forms[:2] == ["F2", "F3"]


def test_heir_above_the_limit_needs_the_larger_proof_and_may_need_a_surety(kb):
    a = A(kb, {**HEIR, "will_exists": "no", "amount_under_limit": "no"})
    assert a.outcome == "heir_large" and "doc.heir_proof_large" in a.documents and "doc.surety_bond" in a.documents
    assert kb.atoms["doc.surety_bond"].optional


def test_a_will_nobody_disputes(kb):
    a = A(kb, {**HEIR, "will_exists": "yes"})
    assert a.outcome == "will" and {"doc.will_copy", "doc.probate_or_loa"} <= set(a.documents)


def test_a_family_dispute_needs_a_court_paper(kb):
    a = A(kb, {**HEIR, "conflict": "heirs_dispute"})
    assert a.outcome == "dispute" and "doc.court_or_probate" in a.documents


def test_a_living_nominee_means_the_family_must_ask_at_the_branch(kb):
    a = A(kb, {"topic": "deposit", "bank": "SBI", "role": "heir", "nominee_exists": "yes", "nominee_alive": "yes"})
    assert a.handoff_id == "H_NOMINEE_ALIVE"


def test_a_dead_nominee_sends_the_claim_to_the_heir_route(kb):
    a = A(kb, {"topic": "deposit", "bank": "SBI", "role": "heir", "nominee_exists": "yes", "nominee_alive": "no"})
    assert a.missing[0] == "conflict"


def test_a_nominee_who_is_not_registered_is_an_heir(kb):
    a = A(kb, {"topic": "deposit", "bank": "SBI", "role": "nominee", "nominee_registered": "no"})
    assert a.missing[0] == "conflict"


def test_locker_routes(kb):
    base = {"topic": "locker", "bank": "SBI"}
    assert A(kb, {**base, "role": "nominee", "nominee_registered": "yes", "conflict": "none"}).outcome == "locker_nominee"
    heir = {**base, "role": "heir", "nominee_exists": "no", "conflict": "none"}
    assert A(kb, {**heir, "will_exists": "no"}).outcome == "locker_heir"
    assert A(kb, {**heir, "will_exists": "yes"}).outcome == "locker_other"
    assert A(kb, {**heir, "conflict": "heirs_dispute"}).outcome == "locker_other"
    ns = A(kb, {**base, "role": "nominee", "nominee_registered": "yes", "conflict": "none"})
    assert "s.locker_procedure" in ns.statements and "doc.claim_form_nominee" in ns.documents


def test_delay_routes(kb):
    base = {"topic": "delayed", "bank": "SBI"}
    assert A(kb, {**base, "docs_acknowledged": "no"}).outcome == "delay_docs"
    assert A(kb, {**base, "docs_acknowledged": "yes", "delay_over_15": "no"}).outcome == "delay_wait"
    late = A(kb, {**base, "docs_acknowledged": "yes", "delay_over_15": "yes"})
    assert late.outcome == "delay_late" and "s.delay_escalate_sbi" in late.statements and "s.delay_escalate_rbi" in late.statements
    other = A(kb, {"topic": "delayed", "bank": "other", "docs_acknowledged": "yes", "delay_over_15": "yes"})
    assert "s.delay_escalate_sbi" not in other.statements and "check.other_bank" in other.statements


def test_another_bank_is_blue_with_a_note(kb):
    a = A(kb, {**NOM, "bank": "other"})
    assert a.status == "blue" and "check.other_bank" in a.statements


def test_two_unsure_answers_give_amber(kb):
    slots = {"topic": "deposit", "bank": "SBI", "role": "nominee"}
    assert A(kb, slots, unsure={"nominee_registered": 2}).status == "amber"
    assert A(kb, slots, unsure={"nominee_registered": 1}).phase == "COLLECT"


def test_user_requested_handoff(kb):
    assert A(kb, {}, forced="handoff.user_request").status == "red"


def test_prune_drops_answers_that_no_longer_apply(kb):
    slots = {**HEIR, "will_exists": "no", "amount_under_limit": "yes"}
    slots["role"] = "nominee"
    slots["nominee_registered"] = "yes"
    prune(kb, slots)
    assert "nominee_exists" not in slots and "will_exists" not in slots and "amount_under_limit" not in slots
