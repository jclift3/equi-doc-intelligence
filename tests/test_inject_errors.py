"""The error-injection eval as a regression guard: the checks must keep catching the errors they were built for."""

from evals.inject_errors import evaluate


def test_checks_catch_injected_errors():
    res = evaluate()
    rate = lambda k: res["by_kind"][k].get("caught", 0) / sum(res["by_kind"][k].values())  # noqa: E731
    assert len(res["false_alarms"]) <= 1  # the one value quoted from the prompt-injection note, held by design
    for kind in ("invented_quote", "month_later", "scale_x1000", "wrong_share_class"):
        assert rate(kind) == 1.0, kind
    for kind in ("misread_number", "misread_in_quote_too", "sign_flipped", "estimate_flag_wrong", "percent_as_decimal"):
        assert rate(kind) >= 0.9, (kind, rate(kind))
    assert rate("month_earlier") >= 0.85, rate("month_earlier")
    assert res["stopped_rate"] >= 0.92


def test_the_evals_page_safety_net_card_has_its_data_in_the_repository():
    """The card read summaries that .gitignore kept out of the repo, so it never rendered."""
    from evals.history import safety_net

    net = safety_net()
    assert net and net["runs"] >= 2 and net["stopped"] > net["stopped_before"] and net["rows"]
