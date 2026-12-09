from reviewer.evidence.store import EvidenceStore
from reviewer.schemas import (
    Chunk, Citation, Claim, ClaimAssessment, DataCheck, Dossier, Finding, Location, Verdict,
)
from reviewer.verify.gate import DOWNGRADE_PREFIX, apply_gate

GOOD = Citation(evidence_id="paper.pdf#p1.b1", quote="We observed a strong effect")
BAD_ID = Citation(evidence_id="paper.pdf#p9.b9", quote="We observed a strong effect")
BAD_Q = Citation(evidence_id="paper.pdf#p1.b1", quote="Nothing like this appears in the text")


def store():
    return EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=[
        Chunk(id="paper.pdf#p1.b1", kind="text", location=Location(file="paper.pdf"),
              text="We observed a strong effect (n = 40)."),
    ])


def dossier():
    return Dossier(
        paper_id="p",
        summary="S.",
        summary_citations=[GOOD, BAD_ID],
        claims=[
            ClaimAssessment(claim=Claim(id="C1", text="good", citations=[GOOD, BAD_Q])),
            ClaimAssessment(claim=Claim(id="C2", text="bad claim", citations=[BAD_ID])),
            ClaimAssessment(claim=Claim(id="C3", text="ok", citations=[GOOD]),
                            verdict=Verdict.VERIFIED, rationale="R.", citations=[BAD_Q]),
        ],
        data_code_checks=[DataCheck(text="recomputed", status="verified", citations=[BAD_Q])],
        reporting_gaps=[Finding(text="gap", citations=[BAD_ID]), Finding(text="no cites")],
        missing_information=[Finding(text="mi", citations=[GOOD])],
    )


def test_gate_rules():
    orig = dossier()
    d, rep = apply_gate(orig, store())
    assert orig == dossier()  # input untouched
    assert d.summary_citations == [GOOD.model_copy(update={"verified": True})]
    assert [a.claim.id for a in d.claims] == ["C1", "C3"]
    assert [c.verified for c in d.claims[0].claim.citations] == [True]
    c3 = d.claims[1]
    assert c3.verdict == Verdict.CANNOT_BE_ASSESSED and c3.rationale == DOWNGRADE_PREFIX + "R."
    assert d.data_code_checks[0].status == "could_not_run"
    assert [f.text for f in d.reporting_gaps] == ["no cites"]
    assert d.missing_information[0].citations[0].verified is True
    assert rep.total == 10 and rep.passed == 4 and rep.failed == 6
    assert rep.by_reason == {"unknown_id": 3, "quote_mismatch": 3}
    assert any(a.startswith("removed claim C2") for a in rep.actions)
    assert any(a.startswith("downgraded C3 verdict Verified") for a in rep.actions)
    assert {r.where for r in rep.records} >= {"summary", "C1 claim", "C3 assessment",
                                               "data_code_checks[0]", "reporting_gaps[0]"}


def test_no_store_fails_everything():
    d, rep = apply_gate(dossier(), None)
    assert rep.passed == 0 and rep.by_reason == {"unknown_id": rep.total}
    assert d.claims == [] and d.summary_citations == []

