import shutil

import pytest

from bank_saathi.config import ROOT
from bank_saathi.kb import KB, KBError, LANGS, PARA_REF, compile_kb


def test_every_text_has_all_three_languages(kb):
    for a in kb.atoms.values():
        for field, by_lang in a.fields.items():
            for lang in LANGS:
                assert by_lang.get(lang, "").strip(), f"{a.id}.{field}.{lang}"


def test_no_paragraph_numbers_in_user_facing_text(kb):
    for a in kb.atoms.values():
        assert not PARA_REF.search(a.all_text()), a.id
        assert not any(PARA_REF.search(x) for x in a.aliases), a.id
    for section in ("ui", "msg", "values", "tags"):
        for key, leaf in kb.strings[section].items():
            assert not any(PARA_REF.search(t) for t in leaf.values()), key


def test_provenance_is_kept_internally_only(kb):
    prov = kb.provenance("doc.death_certificate")
    assert prov and all("loc" in p for p in prov)


def test_slot_values_are_strings(kb):
    for spec in kb.slots.values():
        assert all(isinstance(v, str) for v in spec["values"])
    assert kb.slots["nominee_registered"]["values"] == ["yes", "no", "unsure"]


@pytest.mark.parametrize("query,expected", [
    ("will matlab kya hota hai", "term.will"),
    ("vasiyat kya hai", "term.will"),
    ("वसीयत क्या होती है", "term.will"),
    ("indemnity bond kya hota hai", "term.indemnity_bond"),
    ("nominee matlab kya hota hai", "term.nominee"),
    ("legal heir kaun hota hai", "term.legal_heir"),
    ("jhagda matlab", "term.dispute"),
])
def test_search_finds_the_right_term(kb, query, expected):
    hits = kb.search(query)
    assert hits and hits[0]["id"] == expected, hits


@pytest.mark.parametrize("query", ["mera ghar kahan hai", "weather kaisa hai", "", "mera loan kab khatam hoga"])
def test_search_returns_nothing_for_unknown_topics(kb, query):
    assert kb.search(query) == []


def test_search_never_returns_handoff_atoms(kb):
    for q in ("court order dispute will", "person must help"):
        assert not any(h["id"].startswith(("handoff.", "amber.")) for h in kb.search(q, limit=10))


def test_documents_follow_conditions(kb):
    nominee = {x.id for x in kb.documents_for({"route": "nominee"})}
    heir = {x.id for x in kb.documents_for({"route": "heir_small"})}
    assert "doc.claim_form_nominee" in nominee - heir
    assert "doc.indemnity_bond" in heir - nominee


def test_lint_rejects_a_missing_language(tmp_path):
    copy = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", copy)
    f = copy / "atoms" / "terms.yaml"
    text = f.read_text(encoding="utf-8")
    f.write_text(text.replace('    hi: "वसीयत एक लिखित निर्देश है कि संपत्ति किसे मिलेगी।"\n', ""), encoding="utf-8")
    with pytest.raises(KBError, match="term.will.text: missing language hi"):
        compile_kb(copy, tmp_path / "x.sqlite")


def test_lint_rejects_a_paragraph_reference(tmp_path):
    copy = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", copy)
    f = copy / "atoms" / "terms.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("Look on the passbook", "As in para 8, look on the passbook"), encoding="utf-8")
    with pytest.raises(KBError, match="paragraph reference"):
        compile_kb(copy, tmp_path / "x.sqlite")


def test_kb_rebuilds_when_sources_change(tmp_path):
    copy = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", copy)
    db = tmp_path / "kb.sqlite"
    KB(copy, db)
    f = copy / "atoms" / "terms.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("A nominee is the person", "A nominee is the individual"), encoding="utf-8")
    assert "individual" in KB(copy, db).atoms["term.nominee"].t("text", "en")
