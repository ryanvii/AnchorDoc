"""Offline regression cases for the compliance reader. No private documents or API keys."""

import pytest

from anchordoc import FactAdjudicator, PdfDocument, decide_compliance


CERT = "Certificate held by Acme Ltd for AX-1 in FY2025."
RESPONSE = "We fully comply with the certificate requirement."
REQ = "Attach the certificate."


def facts(quote=CERT, **kwargs):
    return dict(
        {
            "material_required": True,
            "offer_kind": "material",
            "covered": True,
            "against": False,
            "form_issue": False,
            "verbatim_quote": quote,
            "cited_pages": [],
        },
        **kwargs,
    )


class Replay:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.prompts = []

    def chat_json(self, purpose, system, user, **kwargs):
        assert purpose == "anchordoc_compliance_facts"
        self.prompts.append(user)
        return next(self.answers), "{}"


def audit(llm, pages, candidates=None, **kwargs):
    return FactAdjudicator(llm).audit_compliance_item(
        PdfDocument.from_pages(pages),
        "c1",
        "Qualification",
        REQ,
        list(range(1, len(pages) + 1)) if candidates is None else candidates,
        **kwargs,
    )


@pytest.mark.parametrize("kind", ["response", "promise_only", "none"])
def test_response_does_not_replace_an_exhibit(kind):
    v = audit(Replay(facts(RESPONSE, offer_kind=kind)), [RESPONSE])
    assert v.status == "needs_review"
    assert decide_compliance(facts(RESPONSE, offer_kind="response", material_required=False), True)[0] == "pass"


@pytest.mark.parametrize(
    "statement",
    [
        RESPONSE,
        "Example Ltd confirms\ncompliance with all conditions.",
        "我方郑重承诺完全满足证书要求。",
    ],
)
def test_material_label_cannot_promote_a_declaration(statement):
    result = audit(Replay(facts(statement)), [statement])
    assert result.status == "needs_review" and result.quote_verified
    assert result.rule_trace == "R3_DECLARATION_REQUIRES_EXHIBIT"
    assert audit(Replay(facts(statement, material_required=False)), [statement]).status == "pass"


def test_mixed_quote_does_not_transfer_scope_or_proof_between_sentences():
    certificate = "Safety certificate issued to Example for Model-A in 2025."
    response = "We fully comply with all requirements for Example and Model-B in 2026."
    quote = certificate + " " + response

    def check(requirement, product, year):
        return audit(
            Replay(facts(quote)),
            [quote],
            checks=[{"requirement": requirement, "material_required": True}],
            constraints={"entity": "Example", "product": product, "period": year},
        )

    accepted = check("Safety certificate", "Model-A", "2025")
    assert accepted.status == "pass" and accepted.verbatim_quote == certificate
    assert check("Safety certificate", "Model-B", "2026").status == "needs_review"
    assert check("Payment receipt", "Model-A", "2025").status == "needs_review"
    quote = quote.replace("issued to", "was not issued to")
    assert check("Safety certificate", "Model-A", "2025").status == "needs_review"


def test_declaration_can_trigger_search_for_actual_exhibit():
    result = audit(Replay(facts(RESPONSE), facts(CERT)), [RESPONSE, CERT], [1])
    assert result.status == "pass" and result.cited_pages == [2]


@pytest.mark.parametrize("cited", [[], [1], [2, 1], [999], None, "2"])
def test_citation_is_recovered_from_the_actual_page(cited):
    v = audit(Replay(facts(cited_pages=cited)), ["Front cover", CERT])
    assert v.status == "pass" and v.quote_verified and v.cited_pages == [2]
    assert v.facts["cited_pages"] == [2]


def test_no_cross_page_or_unseen_quote():
    v = audit(
        Replay(facts(cited_pages=[3])),
        ["Certificate held by", "Acme Ltd for AX-1 in FY2025.", CERT],
        [1, 2],
        max_rounds=0,
    )
    assert not v.quote_verified and not v.cited_pages and v.status == "needs_review"


def test_missing_on_selected_pages_is_not_proof_of_absence():
    v = audit(Replay(facts("", offer_kind="none", covered=False)), ["Cover", CERT], [1], max_rounds=0)
    assert v.status == "needs_review" and not v.cited_pages


def test_contradiction_requires_proof_and_real_booleans():
    assert decide_compliance(facts(against=True), False)[0] == "needs_review"
    assert decide_compliance(facts(against=True), True)[0] == "fail"
    assert decide_compliance(facts(against=True), True, mandatory=False)[0] == "needs_review"
    assert decide_compliance(facts(covered="false"), True)[0] == "needs_review"
    assert decide_compliance(facts(covered="unknown"), True)[0] == "needs_review"
    assert decide_compliance(facts(covered="true", against="false"), True)[0] == "pass"


@pytest.mark.parametrize("field,wrong", [("entity", "Other Ltd"), ("product", "AX-10"), ("period", "FY2024")])
def test_identity_must_be_in_the_verified_quote(field, wrong):
    scope = {"entity": "Acme Ltd", "product": "AX-1", "period": "FY2025"}
    other = CERT.replace(scope[field], wrong)
    v = audit(Replay(facts(other)), [CERT, other], constraints=scope)
    assert v.quote_verified and v.status == "needs_review"
    assert field in v.reason
    assert audit(Replay(facts()), [CERT], constraints=scope).status == "pass"


ACCEPT = "Signed acceptance record for shipment 425."
MISSING = facts("", offer_kind="none", covered=False, search_terms=["acceptance record"])


def test_pair_recover_on_page_800_or_report_missing():
    req = "Attach the sign-off form."
    for page, expected in ((ACCEPT, "pass"), ("Index", "needs_review")):
        llm = Replay(MISSING, facts(ACCEPT))
        doc = PdfDocument.from_pages(["Front cover"] + ["Logistics"] * 798 + [page])
        v = FactAdjudicator(llm).audit_compliance_item(doc, "c2", "Handover", req, [1])
        e = v.meta["evidence"]
        assert v.status == expected
        if page == ACCEPT:
            assert v.cited_pages == [800] and e["read_pages"] == [1, 800]
            assert e["missing"] == [] and e["stop_reason"] == "satisfied"
            assert "[Page 800]" in llm.prompts[1] and "[Page 1]" not in llm.prompts[1]
        else:
            assert not v.cited_pages and e["missing"] == [req]
            assert len(llm.prompts) == 1 and e["stop_reason"] == "no_matching_pages"


@pytest.mark.parametrize("explicit", [False, True])
def test_split_obligations_preserve_evidence_and_focus_only_on_the_gap(explicit, tmp_path):
    from anchordoc import export_html, export_markdown

    reqs = [REQ, "Include acceptance record."]
    specs = [{"requirement": req, "material_required": True} for req in reqs]
    initial = {"checks": [dict(facts(), id=1, requirement=reqs[0]), dict(MISSING, id=2, requirement=reqs[1])]}
    llm = Replay(initial, {"checks": [dict(facts(ACCEPT), id=2)]})
    v = FactAdjudicator(llm).audit_compliance_item(
        PdfDocument.from_pages([CERT, "Unrelated", ACCEPT]),
        "c2",
        "Exhibits",
        " ".join(reqs),
        [1],
        checks=specs if explicit else None,
    )
    assert v.status == "pass" and v.cited_pages == [1, 3]
    e = v.meta["evidence"]
    assert e["rounds"][1]["checked"] == [2]
    assert e["rounds"][1]["searches"][0]["id"] == 2
    assert [c["pages"] for c in e["checks"]] == [[1], [3]]
    for report in (export_html([v], tmp_path / "a.html").read_text(), export_markdown([v])):
        assert CERT in report and ACCEPT in report and "Follow-up 1" in report


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [dict(facts(), id=1, requirement="Attach")],
        [dict(facts(), id=1, requirement=REQ, constraints={"entity": "Acme Ltd"})],
    ],
)
def test_bad_auto_plan_cannot_drop_text_or_invent_scope(bad):
    v = audit(Replay({"checks": bad}), [CERT])
    assert v.status == "needs_review" and v.meta["evidence"]["stop_reason"] == "invalid_plan"


def test_explicit_missing_or_duplicate_answers_cannot_pass():
    plan = [{"requirement": REQ}, {"requirement": "Attach the acceptance record."}]
    row = dict(facts(), id=1)
    for rows in ([row], [row, row], [row, dict(row, id=5)]):
        v = audit(Replay({"checks": rows}), [CERT], checks=plan)
        assert v.status == "needs_review" and v.meta["evidence"]["missing"]


def test_extra_page_and_round_limits_and_no_repeats():
    pages = ["Certificate index"] * 8
    for rounds, budget, expected, stop in [
        (0, 4, 0, "round_budget"),
        (2, 0, 0, "page_budget"),
        (2, 1, 1, "page_budget"),
        (1, 6, 3, "round_budget"),
        (3, 5, 5, "page_budget"),
    ]:
        llm = Replay(MISSING, MISSING, MISSING)
        v = audit(llm, pages, [1, 1, 0, 33], max_rounds=rounds, max_extra_pages=budget)
        e = v.meta["evidence"]
        assert v.status == "needs_review" and e["stop_reason"] == stop
        assert len(e["read_pages"]) == len(set(e["read_pages"])) == expected + 1
        assert e["extra_pages"] == expected
        assert len(llm.prompts) <= rounds + 1


def test_unresolved_mandatory_material_cannot_be_downgraded():
    response = facts(RESPONSE, offer_kind="response", material_required=False)
    v = audit(Replay(MISSING, response), ["Cover", RESPONSE], [1])
    assert v.status == "needs_review" and v.meta["evidence"]["checks"][0]["material_required"]


def test_followup_cannot_drop_a_subject_or_skip_a_conflict():
    scope = {"product": "BX-2"}
    v = audit(Replay(MISSING, facts()), ["Cover", CERT], [1], constraints=scope)
    assert v.status == "needs_review" and "product" in v.reason
    llm = Replay(facts(against=True))
    v = audit(llm, [CERT, CERT], [1])
    assert v.status == "fail" and v.meta["evidence"]["stop_reason"] == "explicit_violation"


def test_chinese_and_long_page_excerpts():
    quote = "甲公司质量管理体系认证证书有效期至2028年12月。"
    req = "提供质量管理体系认证证书。"
    llm = Replay(facts("", covered=False, offer_kind="none"), facts(quote))
    v = FactAdjudicator(llm).audit_compliance_item(
        PdfDocument.from_pages(["封面", "图文" * 3000 + quote]),
        "cn",
        "资质",
        req,
        [1],
        constraints={"entity": "甲公司", "period": "2028年"},
    )
    assert v.status == "pass" and v.cited_pages == [2]
    assert v.meta["evidence"]["excerpted_pages"] == [2]


@pytest.mark.parametrize(
    "args",
    [
        {"max_rounds": -1},
        {"max_extra_pages": 2.3},
        {"constraints": {"typo": "ABC"}},
        {"checks": []},
        {"checks": [{"requirement": REQ, "material_required": "false"}]},
    ],
)
def test_bad_inputs_are_rejected(args):
    with pytest.raises(ValueError):
        audit(Replay(), [CERT], **args)


def test_cli_audit_real_pdf(tmp_path, monkeypatch):
    import json
    from anchordoc import cli
    from benchmarks.run_adversarial_verify import build_sample_filing_pdf

    pdf = build_sample_filing_pdf(tmp_path / "filing.pdf")
    item = {
        "title": "Limit",
        "requirement": "Supply covenant limit.",
        "checks": [{"requirement": "Supply covenant limit.", "material_required": True}],
    }
    checklist = tmp_path / "check.json"
    checklist.write_text(json.dumps([item]))
    output = tmp_path / "output.json"
    quote = "Covenant Limit: Debt-to-Asset Ratio shall not exceed 65.0% at fiscal year-end."
    llm = Replay(facts(quote, cited_pages=[1]))
    monkeypatch.setattr(cli, "CachedLLM", lambda **kwargs: llm)
    assert (
        cli.main(
            [
                "audit",
                str(pdf),
                "--route",
                "read_all",
                "--checklist",
                str(checklist),
                "--json",
                str(output),
                "--max-rounds",
                "0",
                "--max-extra-pages",
                "0",
            ]
        )
        == 0
    )
    row = json.loads(output.read_text())[0]
    assert row["status"] == "pass" and row["cited_pages"] == [3]
    assert row["meta"]["evidence"]["read_pages"] == [1, 2, 3]


def test_scope_rejects_a_truncated_identifier_even_in_a_verbatim_prefix():
    v = audit(
        Replay(facts("Certificate held by Acme Ltd for AX-1")),
        [CERT.replace("AX-1", "AX-10")],
        constraints={"product": "AX-1"},
    )
    assert not v.quote_verified and v.status == "needs_review"


def test_changing_target_from_another_obligation_during_followup():
    initial = {"checks": [dict(facts(), id=1), dict(MISSING, id=2)]}
    checks = [{"requirement": REQ}, {"requirement": "Signed acceptance record"}]
    v = audit(Replay(initial, dict(facts(ACCEPT), id=1)), [CERT, ACCEPT], [1], checks=checks)
    assert v.status == "needs_review" and v.meta["evidence"]["missing"] == ["Signed acceptance record"]


def test_cli_paired_exhibits_and_reports(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from anchordoc import cli
    from examples.evidence_followup import ScriptedReader, run

    class LocalReader(ScriptedReader):
        def chat_json(self, purpose, system, user, **kwargs):
            if purpose == "anchordoc_qexp":
                return {"keywords": []}, "{}"
            if purpose == "anchordoc_locate":
                return {"ranked_pages": [1], "sufficient": True}, "{}"
            return super().chat_json(purpose, system, user, **kwargs)

    run(tmp_path)
    monkeypatch.setattr(cli, "CachedLLM", lambda **kwargs: LocalReader())
    checks = Path(__file__).resolve().parents[1] / "examples" / "evidence_checklist.json"
    for name, rounds, expected in [
        ("complete", 2, "pass"),
        ("missing", 2, "needs_review"),
        ("complete", 0, "needs_review"),
    ]:
        args = [
            "audit",
            str(tmp_path / f"{name}.pdf"),
            "--checklist",
            str(checks),
            "--top-k",
            "1",
            "--route",
            "full_pool",
            "--max-rounds",
            str(rounds),
            "--max-extra-pages",
            "1",
            "--json",
            str(tmp_path / "cli.json"),
            "--markdown",
            str(tmp_path / "cli.md"),
            "--html",
            str(tmp_path / "cli.html"),
        ]
        assert cli.main(args) == 0
        row = json.loads((tmp_path / "cli.json").read_text())[0]
        assert row["status"] == expected
        assert row["cited_pages"] == ([1, 3] if expected == "pass" else [1])
        assert "data:image/png;base64," in (tmp_path / "cli.html").read_text()
        assert "Signed acceptance record" in (tmp_path / "cli.md").read_text()


def test_non_evidence_with_inconsistent_against_flag_is_not_fatal():
    assert decide_compliance(facts(offer_kind="none", against=True), True)[0] == "needs_review"


def test_wrong_period_on_page_one_is_corrected_by_followup():
    old = CERT.replace("FY2025", "FY2024")
    llm = Replay(facts(old), facts())
    v = audit(llm, [old, CERT], [1], constraints={"period": "FY2025"})
    assert v.status == "pass" and v.cited_pages == [2]
    assert v.meta["evidence"]["rounds"][0]["outcomes"][0]["rule"] == "R8_SCOPE_UNVERIFIED"


def test_form_issue_is_retained_when_other_evidence_is_found():
    initial = {"checks": [dict(facts(form_issue=True), id=1), dict(MISSING, id=2)]}
    checks = [{"requirement": REQ}, {"requirement": "Signed acceptance record"}]
    v = audit(Replay(initial, dict(facts(ACCEPT), id=2)), [CERT, ACCEPT], [1], checks=checks)
    assert v.status == "needs_review" and v.meta["evidence"]["missing"] == [REQ]
    assert v.meta["evidence"]["rounds"][1]["checked"] == [2]


def test_declaration_plus_independent_exhibit_binds_only_the_exhibit():
    issued = "Certificate issued to Acme for AX-1 in 2025."
    scope = {"entity": "Acme", "product": "AX-1", "period": "2025"}

    def run(page, **flags):
        return audit(
            Replay(facts(RESPONSE, exhibit_quote=issued, **flags)), [RESPONSE, page],
            constraints=scope, max_rounds=0,
        )

    result = run(issued)
    assert result.status == "pass" and result.cited_pages == [2]
    assert result.verbatim_quote == issued
    assert "exhibit_quote" not in result.facts
    assert run("No " + issued).status == "needs_review"
    assert run(issued.replace("AX-1", "AX-10")).status == "needs_review"
    assert run(issued, form_issue=True).status == "needs_review"
    assert run(issued, against=True).status != "pass"
    assert run(issued, covered=False).status == "needs_review"
    unseen = audit(Replay(facts(RESPONSE, exhibit_quote=issued)), [RESPONSE, issued], [1], max_rounds=0)
    assert unseen.status == "needs_review"


def test_chinese_declaration_and_issuance_require_separate_sentences():
    text = "我方承诺完全满足要求。证书签发给甲公司。"
    checks = [{"requirement": "提供证书", "material_required": True}]
    v = audit(Replay(facts(text)), [text], checks=checks, constraints={"entity": "甲公司"})
    assert v.status == "pass" and v.verbatim_quote == "证书签发给甲公司。"
    for invalid in ["证书签发给甲公司已作废。", "证书签发给乙公司。"]:
        text = "我方承诺满足甲公司要求。" + invalid
        v = audit(Replay(facts(text)), [text], checks=checks, constraints={"entity": "甲公司"})
        assert v.status == "needs_review"


def test_passing_numeric_obligation_cannot_clear_missing_exhibit():
    duration = "Duration is 120 days."
    checks = [{"requirement": REQ, "material_required": True},
              {"requirement": "Duration of 120 days.", "material_required": False}]
    replies = {"checks": [facts(RESPONSE, id=1), facts(duration, id=2, material_required=False)]}
    llm = Replay(replies, facts("Certificate pending.", id=1, offer_kind="response", material_required=False))
    v = audit(llm, [RESPONSE + " " + duration, "Certificate pending."], [1], checks=checks)
    assert v.status == "needs_review" and len(llm.prompts) == 2
    a, b = v.meta["evidence"]["checks"]
    assert a["material_required"] and b["status"] == "pass"


def test_image_continuations_are_disclosed_even_when_text_passes():
    reader = Replay(facts())
    v = audit(reader, [CERT, "", "3", "Section 2 - Prices", ""], [1], max_extra_pages=0)
    ev = v.meta["evidence"]
    assert ev["visual_review_pages"] == [2, 3]
    assert ev["read_pages"] == [1] and v.cited_pages == [1]
    assert len(reader.prompts) == 1


def test_pending_continuation_spends_budget_only_on_readable_fragments():
    fragment = "Issued to Acme."
    reader = Replay(facts(RESPONSE), facts(fragment))
    v = audit(reader, [RESPONSE, "", fragment, "faint stamp"], [1], max_extra_pages=1)
    ev = v.meta["evidence"]
    assert ev["read_pages"] == [1, 3] and ev["visual_review_pages"] == [2, 4]
    assert v.cited_pages == [3]
    scans = audit(Replay(facts(RESPONSE)), [RESPONSE, "", ""], [1])
    assert scans.status == "needs_review" and scans.meta["evidence"]["visual_review_pages"] == [2, 3]


def test_scan_queue_respects_document_and_bookmark_boundaries():
    from anchordoc import DocumentSet

    proof = PdfDocument.from_pages([CERT, "", ""])
    docset = {"rules": PdfDocument.from_pages([REQ]), "proof": proof, "other": PdfDocument.from_pages([""])}
    item = {"id": "c1", "source": {"document": "rules", "page": 1, "quote": REQ}}
    for bookmarks, pages in [([], [2, 3]), ([(1, "Next", 3)], [2])]:
        proof.toc_bookmarks = bookmarks
        docs = DocumentSet(docset, {"rules": "rule", "proof": "evidence", "other": "evidence"})
        result = docs.audit(item, Replay(facts()), top_k=1, max_rounds=0)
        assert result["visual_review"] == [{"document": "proof", "page": p} for p in pages]
        assert result["checks"][0]["citations"] == [{"document": "proof", "page": 1}]


def test_unverified_attachment_title_still_surfaces_scanned_pages(tmp_path):
    from anchordoc import export_html, export_markdown

    v = audit(Replay(MISSING), ["Certificate", "", "第 3 页", "Appendix B", ""], [1], max_rounds=0)
    assert v.status == "needs_review" and not v.cited_pages
    assert v.meta["evidence"]["visual_review_pages"] == [2, 3]
    for report in [export_html([v], tmp_path / "visual.html").read_text(), export_markdown([v])]:
        assert "Visual review pending" in report
    marker = audit(Replay(facts("Page 1")), ["Page 1"])
    assert not marker.cited_pages and marker.status == "needs_review"
