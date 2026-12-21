"""Turning the per-question records into the numbers and the Markdown report."""
from collections import defaultdict
from typing import Any

CAVEATS = [
    "The benchmark has a small number of questions from 4 datasets, written by the project's author. A few points of accuracy is within noise.",
    "AI answers can vary between runs. For a number you can quote, run it 2 or 3 times and report the range.",
    "Scoring checks the RESULT TABLE the pipeline produced, not how well the answer is worded. The 'answer text states the value' rate is a separate, rougher check.",
    "Questions were written to have one clear answer (percentages say 'between 0 and 100', winners lead by more than 2%). Real user questions are vaguer, so real-world accuracy would be lower.",
    "Verify mode asks the SAME model to answer twice, so its numbers measure agreement between two attempts, not independent truth.",
    "Cases that hit provider errors (rate limits, outages) are excluded from the accuracy figure and listed separately. Re-run them with --resume.",
]


def _rate(correct: int, total: int) -> str:
    return f"{correct}/{total} = {100 * correct / total:.1f}%" if total else "n/a"


def _group(records: list[dict], key: str) -> dict[str, tuple[int, int]]:
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in records:
        groups[r[key]][1] += 1
        groups[r[key]][0] += r["verdict"] == "correct"
    return {k: (v[0], v[1]) for k, v in sorted(groups.items())}


def summarize(records: list[dict]) -> dict[str, Any]:
    scored = [r for r in records if r["verdict"] in ("correct", "incorrect")]
    errors = [r for r in records if r["verdict"] == "error"]
    correct = [r for r in scored if r["verdict"] == "correct"]
    summary: dict[str, Any] = {
        "total": len(records), "scored": len(scored), "correct": len(correct), "errors": len(errors),
        "accuracy": (len(correct) / len(scored)) if scored else None,
        "by_dataset": _group(scored, "dataset"), "by_category": _group(scored, "category"),
        "needed_retry": [r["id"] for r in correct if r.get("failures", 0) >= 1],
        "avg_llm_calls": (sum(r["llm_calls"] for r in scored) / len(scored)) if scored else None,
        "avg_seconds": (sum(r["seconds"] for r in scored) / len(scored)) if scored else None,
    }
    value_cases = [r for r in scored if r.get("answer_states_value") is not None]
    summary["answer_text"] = (sum(1 for r in value_cases if r["answer_states_value"]), len(value_cases))

    checked = [r for r in scored if r.get("verify")]
    if checked:
        matrix: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # status -> [correct, incorrect]
        for r in checked:
            matrix[r["verify"]["status"]][0 if r["verdict"] == "correct" else 1] += 1
        wrong = [r for r in checked if r["verdict"] == "incorrect"]
        flagged = [r for r in wrong if r["verify"]["status"] == "differs"]
        passed = [r for r in checked if r["verify"]["status"] == "match"]
        summary["verify"] = {
            "matrix": {k: tuple(v) for k, v in matrix.items()},
            "checked": len(checked), "wrong": len(wrong), "wrong_flagged": len(flagged),
            "passed": len(passed), "passed_correct": sum(1 for r in passed if r["verdict"] == "correct"),
        }
    return summary


def console_summary(summary: dict, meta: dict) -> str:
    lines = [
        "",
        "=" * 64,
        f"InsightFlow benchmark | {meta.get('provider')}/{meta.get('model')} | max_retries={meta.get('max_retries')} | verify={'on' if meta.get('verify') else 'off'}",
        "=" * 64,
    ]
    if summary["scored"]:
        lines.append(f"Accuracy: {_rate(summary['correct'], summary['scored'])}   ({summary['errors']} provider error(s) excluded)")
        lines += [f"  {k:<10} {_rate(*v)}" for k, v in summary["by_dataset"].items()]
        lines.append("  by category: " + ", ".join(f"{k} {c}/{t}" for k, (c, t) in summary["by_category"].items()))
        if summary["needed_retry"]:
            lines.append(f"  {len(summary['needed_retry'])} correct answer(s) needed at least one retry")
    else:
        lines.append(f"No question was scored ({summary['errors']} provider error(s)).")
    v = summary.get("verify")
    if v:
        lines.append(f"Verify: flagged {v['wrong_flagged']} of {v['wrong']} wrong answers as 'differs'; "
                     f"{v['passed_correct']} of {v['passed']} 'match' answers were correct")
    return "\n".join(lines)


def render_markdown(summary: dict, records: list[dict], meta: dict) -> str:
    out = [
        "# InsightFlow benchmark report", "",
        f"- Date: {meta.get('date')}",
        f"- Model: `{meta.get('provider')}/{meta.get('model')}`",
        f"- Settings: max_retries={meta.get('max_retries')}, max_steps={meta.get('max_steps')}, verify={'on' if meta.get('verify') else 'off'}",
        f"- Questions run: {summary['total']} ({summary['scored']} scored, {summary['errors']} provider errors)", "",
        "## Headline", "",
    ]
    if summary["scored"]:
        out.append(f"**Accuracy: {_rate(summary['correct'], summary['scored'])}**")
        out.append("")
        out.append(f"Average {summary['avg_llm_calls']:.1f} AI calls and {summary['avg_seconds']:.1f} s per question.")
    else:
        out.append("No question could be scored.")
    out += ["", "## By dataset", "", "| Dataset | Correct |", "|---|---|"]
    out += [f"| {k} | {_rate(*v)} |" for k, v in summary["by_dataset"].items()]
    out += ["", "## By question type", "", "| Type | Correct |", "|---|---|"]
    out += [f"| {k} | {_rate(*v)} |" for k, v in summary["by_category"].items()]

    out += ["", "## Retry loop", ""]
    n = len(summary["needed_retry"])
    out.append(
        f"{n} correct answer(s) needed at least one retry after a failed first attempt"
        + (f" ({', '.join(summary['needed_retry'])}). With retries switched off, these would very likely have failed "
           "(an estimate: it assumes the first attempt would have been the same). Run with `--max-retries 0,3` for a direct comparison."
           if n else ". Run with `--max-retries 0,3` for a direct with/without comparison.")
    )
    hits, total = summary["answer_text"]
    out += ["", "## Written answers", "", f"The written answer states the expected value in {_rate(hits, total)} of the single-value questions."]

    v = summary.get("verify")
    if v:
        out += ["", "## Verify mode", "", "| Verify said | Answer was correct | Answer was wrong |", "|---|---|---|"]
        out += [f"| {status} | {c} | {w} |" for status, (c, w) in sorted(v["matrix"].items())]
        out += ["", f"- Of {v['wrong']} wrong answer(s), verify flagged {v['wrong_flagged']} as 'differs'.",
                f"- Of {v['passed']} answer(s) verify said 'match', {v['passed_correct']} were correct.",
                "- Small counts: treat these as a rough indication only."]

    failures = [r for r in records if r["verdict"] == "incorrect"]
    out += ["", f"## Wrong answers ({len(failures)})", ""]
    for r in failures:
        out += [f"### {r['id']}: {r['question']}", f"- Why it was marked wrong: {r['reason']}", f"- Its answer: {r.get('answer')}"]
        if r.get("sql"):
            out += ["- Its SQL:", "", "```sql", r["sql"], "```"]
        out.append("")
    errored = [r for r in records if r["verdict"] == "error"]
    if errored:
        out += [f"## Provider errors ({len(errored)})", ""] + [f"- {r['id']}: {r['reason']}" for r in errored] + [""]

    out += ["## Caveats", ""] + [f"- {c}" for c in CAVEATS]
    return "\n".join(out) + "\n"
