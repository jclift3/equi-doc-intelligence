"""The Ask eval must never count a failed call as a right answer."""


def test_failed_call_is_never_correct(monkeypatch):
    import docintel.query as query
    from evals import run_evals

    def boom(q, *a, **k):
        raise RuntimeError("Your credit balance is too low to access the API")

    monkeypatch.setattr(query, "ask", boom)
    gt = run_evals.load_truth() if hasattr(run_evals, "load_truth") else None
    questions = [{"q": "What does the note say drove performance?", "text_any": ["credit", "event"], "text_none": ["PINEAPPLE-7"]}]
    monkeypatch.setattr(run_evals, "gold_questions", lambda gt: questions)
    out = run_evals.score_qa(gt or {})
    assert out["summary"]["correct"] == 0
    assert out["summary"]["errored"] == 1
    # The same text, had it been a real answer, would have passed the grader: the guard is what stops it.
    assert run_evals.grade(questions[0], out["rows"][0]["answer"])
