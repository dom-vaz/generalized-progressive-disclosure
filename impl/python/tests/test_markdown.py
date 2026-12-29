import progressive_disclosure as pd
from progressive_disclosure_markdown import MarkdownProvider, sample_document


def test_the_sample_grows_one_level_at_a_time() -> None:
    md = MarkdownProvider(sample_document(), name="policy")
    ep = pd.Episode.open(md.build(), {"words": 1000}, provider=md)
    assert [u.id for u in ep.frontier().available] == ["refund-policy"]
    ep.apply(pd.Disclose(("refund-policy",)))
    ids = {u.id for u in ep.frontier().available}
    assert ids == {
        "refund-policy/physical-goods",
        "refund-policy/digital-goods",
        "refund-policy/exceptions",
    }
    ep.apply(pd.Disclose(("refund-policy/digital-goods",)))
    ids = {u.id for u in ep.frontier().available}
    assert "refund-policy/digital-goods/subscriptions" in ids
    assert "refund-policy/digital-goods#text" in ids


def test_cost_is_the_word_count_of_the_payload() -> None:
    """Obligation O-3, checked here with the same oracle that the adapter declares."""
    md = MarkdownProvider(sample_document())
    stack = [md.build().units[0]]
    seen = 0
    while stack:
        u = stack.pop()
        seen += 1
        assert u.cost["words"].estimate == len(str(u.payload).split())
        stack.extend(md.extend(u).units if u.covers == "pending" else ())
    assert seen > 6


def test_headings_in_code_and_repeated_titles() -> None:
    text = "# A\n\nlead\n\n```\n# not a heading\n```\n\n## B\n\nx\n\n## B\n\ny\n"
    md = MarkdownProvider(text)
    kids = md.all_covers("a")
    assert kids == ["a/b", "a/b-2", "a#text"]
    assert "# not a heading" in str(md.payload("a#text"))


def test_a_gradient_budget_never_rejects() -> None:
    md = MarkdownProvider(sample_document())
    ep = pd.Episode.open(md.build(), {"words": 5}, provider=md)
    ep.apply(pd.Disclose(("refund-policy",)))
    assert ep.status == "open"
    assert any(isinstance(e, pd.LimitCrossed) for e in ep.events)
