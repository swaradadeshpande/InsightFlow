import re
from collections import Counter

import pytest

from benchmark.cases import CASES, CATEGORIES, KINDS, select_cases
from benchmark.datasets import DATASETS, is_available, load_frame, sha256_of
from benchmark.runner import check_reference_answers

needs_public = pytest.mark.skipif(
    not all(is_available(n) for n in DATASETS), reason="public datasets not downloaded (python -m benchmark.fetch_datasets)"
)


def test_there_are_about_fifty_distinct_well_formed_questions():
    assert 50 <= len(CASES) <= 60
    assert len({c.id for c in CASES}) == len(CASES) == len({c.question for c in CASES})
    for case in CASES:
        assert case.dataset in DATASETS and case.kind in KINDS and case.category in CATEGORIES, case.id
        assert 20 <= len(case.question) <= 220 and case.question.endswith(("?", ".")), case.id
        assert (case.kind == "unanswerable") == (case.category == "unanswerable") == (case.sql is None) == (case.expected is None), case.id


def test_every_dataset_has_several_questions_and_the_mix_is_varied():
    per_dataset = Counter(c.dataset for c in CASES)
    assert set(per_dataset) == set(DATASETS) and min(per_dataset.values()) >= 5
    per_category = Counter(c.category for c in CASES)
    assert set(per_category) == set(CATEGORIES) and per_category["unanswerable"] == 4


def test_percentage_questions_say_which_scale_to_use():
    for case in CASES:
        if re.search(r"what percentage|as a percentage|survival rate|margin", case.question, re.IGNORECASE) and case.kind != "unanswerable":
            assert "between 0 and 100" in case.question, case.id


def test_the_sales_file_is_bundled_with_the_expected_shape():
    frame = load_frame("sales")
    assert frame.shape == (1500, 22) and DATASETS["sales"].path.exists()


def test_select_cases_filters():
    assert {c.dataset for c in select_cases(datasets=["tips"])} == {"tips"}
    assert [c.id for c in select_cases(ids=["sales-01", "tips-03"])] == ["sales-01", "tips-03"]
    assert {c.category for c in select_cases(categories=["ratio"])} == {"ratio"}


def test_sales_answer_key_agrees_between_pandas_and_sql():
    outcomes = check_reference_answers(select_cases(datasets=["sales"]))
    failures = [(c.id, v.reason) for c, v in outcomes if not v.correct]
    assert not failures and len(outcomes) == 22


@needs_public
def test_every_answer_key_agrees_between_pandas_and_sql():
    outcomes = check_reference_answers(CASES)
    failures = [(c.id, v.reason) for c, v in outcomes if not v.correct]
    assert not failures and len(outcomes) == len(CASES) - 4


@needs_public
def test_public_files_match_the_checksums_the_answers_were_computed_from():
    for dataset in DATASETS.values():
        if dataset.sha256:
            assert sha256_of(dataset.path) == dataset.sha256, dataset.name


@needs_public
def test_every_expected_answer_can_be_computed():
    for case in CASES:
        if case.kind != "unanswerable":
            assert case.expected_options(load_frame(case.dataset)), case.id
