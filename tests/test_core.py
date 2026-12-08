from pathlib import Path

import pytest

from termsense.agents import ground_bullets, quote_in_text
from termsense.extractors import extract, html_to_text
from termsense.fake_llm import FakeLLM
from termsense.models import Bullet, Category, Clause, Severity
from termsense.pipeline import Pipeline, PipelineError
from termsense.segmenter import chunk_clauses, segment

SAMPLE = (Path(__file__).parent.parent / "samples" / "sample_tos.txt").read_text(encoding="utf-8")


# ---------------------------------------------------------------- segmenter

def test_segment_numbers_clauses_and_keeps_text():
    clauses = segment(SAMPLE)
    assert [c.id for c in clauses[:3]] == ["C1", "C2", "C3"]
    joined = " ".join(c.text for c in clauses)
    assert "binding individual arbitration" in joined
    assert "class action" in joined


def test_segment_drops_menu_noise():
    text = "Home\nLog in\nSign up\n\n" + SAMPLE + "\n\nBack to top\n© 2026 Streamly"
    joined = " ".join(c.text for c in segment(text))
    assert "Log in" not in joined and "Back to top" not in joined


def test_segment_splits_very_long_paragraphs():
    long_para = " ".join(["This sentence is about data sharing with partners."] * 120)
    clauses = segment(long_para)
    assert len(clauses) > 1
    assert all(len(c.text) <= 3000 for c in clauses)


def test_handles_windows_cr_line_endings():
    assert len(segment(SAMPLE.replace("\n", "\r"))) == len(segment(SAMPLE))


def test_chunking_respects_size():
    clauses = [Clause(id=f"C{i}", text="x" * 500) for i in range(10)]
    chunks = chunk_clauses(clauses, 1200)
    assert all(sum(len(c.text) for c in ch) <= 1200 for ch in chunks)
    assert sum(len(ch) for ch in chunks) == 10


# ---------------------------------------------------------------- verifier grounding

def test_quote_matching_tolerates_quotes_and_spacing():
    text = "The service is provided “as is” without   warranties of any kind."
    assert quote_in_text('The service is provided "as is" without warranties of any kind', text)
    assert not quote_in_text("We will never share your data", text)


def test_ground_bullets_drops_invented_and_repairs_ids():
    clauses = [Clause(id="C1", text="We may sell your data to partners."),
               Clause(id="C2", text="You can cancel at any time from settings.")]
    real_wrong_id = Bullet(severity=Severity.green, category=Category.cancellation_refunds,
                           text="You can cancel any time.", clause_ids=["C1"],
                           quote="You can cancel at any time from settings.")
    invented = Bullet(severity=Severity.red, category=Category.data_sharing, text="They read your emails.",
                      clause_ids=["C1"], quote="We read all of your emails.")
    kept, dropped = ground_bullets([real_wrong_id, invented], clauses)
    assert dropped == 1
    assert len(kept) == 1 and kept[0].clause_ids == ["C2"]


# ---------------------------------------------------------------- pipeline

def test_pipeline_end_to_end_with_fake_llm():
    llm = FakeLLM()
    stages = []
    report = Pipeline(llm).run(SAMPLE, title="t", progress=lambda s, p: stages.append(p))
    assert report.overall_risk == Severity.red
    assert any(b.category == Category.dispute_resolution and b.severity == Severity.red for b in report.bullets)
    # red bullets come first
    order = [b.severity for b in report.bullets]
    assert order == sorted(order, key=["red", "yellow", "green"].index)
    # every agent ran, and progress is monotonic
    assert {"ClassifierOutput", "RiskOutput", "SimplifierOutput", "VerifierOutput"} <= set(llm.calls)
    assert stages == sorted(stages) and stages[-1] == 1.0
    assert report.stats["dropped_no_quote"] == 0


def test_pipeline_rejects_tiny_input():
    with pytest.raises(PipelineError):
        Pipeline(FakeLLM()).run("I agree.")


# ---------------------------------------------------------------- extractors

def test_html_extraction_skips_scripts_and_nav():
    html = "<nav>Menu</nav><script>evil()</script><h1>Terms</h1><p>You agree to arbitration.</p>"
    text = html_to_text(html)
    assert "arbitration" in text and "evil" not in text and "Menu" not in text


def test_extract_rejects_unknown_type():
    with pytest.raises(ValueError):
        extract("x.exe", b"MZ")


def test_align_bullets_restores_dropped_and_requoted_findings():
    from termsense.agents import align_bullets
    from termsense.models import Bullet, Category, Finding, Severity

    f1 = Finding(category=Category.payments_renewal, severity=Severity.red, title="Auto-renew",
                 explanation="It renews automatically.", clause_ids=["C3"], quote="Your subscription will automatically renew")
    f2 = Finding(category=Category.cancellation_refunds, severity=Severity.red, title="No refunds",
                 explanation="You never get money back.", clause_ids=["C3"], quote="All fees are non-refundable")
    merged = Bullet(severity=Severity.yellow, category=Category.payments_renewal, text="It renews and no refunds.",
                    clause_ids=["C3", "C4"], quote="something else")
    out = align_bullets([merged], [f1, f2])
    assert [b.quote for b in out] == [f1.quote, f2.quote]
    assert out[0].text == "It renews and no refunds." and out[0].severity == Severity.red
    assert out[1].text == "You never get money back."
