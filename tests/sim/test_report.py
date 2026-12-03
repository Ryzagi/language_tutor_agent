from collections import Counter

import pytest

from coach.sim.report import ALLOWANCE, Figure, Target, table, targets, verdict

HELPED = "Held at 55%: helped by the stuck rule within 21 days, 3/day"
LATE = "Second checks that waited past the next side slot, 1/day"
PREREQS = "Prerequisites checked before their theme's first exercise, 3/day"


@pytest.mark.parametrize(
    "value, spec, bound, allowance, expected",
    [
        (0.70, 0.70, "at least", ALLOWANCE, "met"),
        (0.65, 0.70, "at least", ALLOWANCE, "within allowance"),
        (0.6483, 0.70, "at least", ALLOWANCE, "missed"),
        (0.15, 0.20, "at least", ALLOWANCE, "within allowance"),  # 90 of 600: on the edge
        (0.10, 0.10, "at most", ALLOWANCE, "met"),
        (0.15, 0.10, "at most", ALLOWANCE, "within allowance"),
        (0.1517, 0.10, "at most", ALLOWANCE, "missed"),
        (0.0099, 0.01, "below", 0.0, "met"),
        (0.01, 0.01, "below", 0.0, "missed"),
        (0.0, 0.0, "at most", 0.0, "met"),
        (0.0017, 0.0, "at most", 0.0, "missed"),
    ],
)
def test_verdict(value, spec, bound, allowance, expected):
    assert verdict(Target(HELPED, spec, bound, allowance), Figure(value, 600)) == expected


def test_nothing_measured_is_missed():
    assert verdict(Target(LATE, 0.0, "at most", 0.0), Figure(0.0, 0)) == "missed"
    assert verdict(Target(LATE, 0.0, "at most", 0.0, by_construction=True), Figure(0.0, 0)) == "missed"


@pytest.mark.parametrize(
    "spec, bound, allowance, value, expected",
    [
        (0.0, "at most", 0.0, 0.0, "holds by construction"),
        (0.0, "at most", 0.0, 0.0017, "missed"),
        (0.92, "at least", ALLOWANCE, 1.0, "holds by construction"),
        (0.92, "at least", ALLOWANCE, 0.92, "holds by construction"),
        (0.92, "at least", ALLOWANCE, 0.90, "missed"),  # never "within allowance": such a row cannot fall short
    ],
)
def test_a_row_that_holds_by_construction_says_so(spec, bound, allowance, value, expected):
    target = Target(PREREQS, spec, bound, allowance, by_construction=True)
    assert verdict(target, Figure(value, 600)) == expected


def test_the_table_puts_each_measured_figure_beside_its_target():
    text = table(
        [
            (Target(HELPED, 0.70, "at least", ALLOWANCE), Figure(0.65, 600)),
            (Target(LATE, 0.0, "at most", 0.0), Figure(0.0, 0)),
            (Target(PREREQS, 0.92, "at least", ALLOWANCE, by_construction=True), Figure(1.0, 240)),
        ]
    )
    assert text.splitlines() == [
        "| Target | Spec | Measured | Verdict |",
        "|---|---|---|---|",
        f"| {HELPED} | at least 70% | 65.00% | within allowance |",
        f"| {LATE} | at most 0% | nothing measured | missed |",
        f"| {PREREQS} | at least 92% | 100.00% | holds by construction |",
    ]


def test_the_second_checks_and_prerequisites_rows_hold_by_construction():
    # pick_side serves ready second checks first, and a main slot starts no theme with an unchecked prerequisite
    marked = [t.name for t, _ in targets() if t.by_construction]
    assert len(marked) == 8
    assert all(name.startswith(("Second checks that waited", "Prerequisites checked")) for name in marked)


def test_the_report_has_a_row_for_every_target_test_case():
    # targets() only lists them: no simulation runs here
    found = Counter((t.spec, t.bound, t.allowance) for t, _ in targets())
    assert found == Counter(
        {
            (0.10, "at most", ALLOWANCE): 4,  # correctly placed
            (0.20, "at least", ALLOWANCE): 1,  # placed too high: 1 a day
            (0.50, "at least", ALLOWANCE): 1,  # 3 a day
            (0.65, "at least", ALLOWANCE): 1,  # 5 a day
            (0.75, "at least", ALLOWANCE): 1,  # 10 a day
            (0.01, "below", 0.0): 4,  # overdue reviews
            (0.0, "at most", 0.0): 4,  # second checks
            (0.92, "at least", ALLOWANCE): 4,  # prerequisites
            (0.70, "at least", ALLOWANCE): 8,  # stuck, held at 55% and at 60%
            (0.90, "at least", ALLOWANCE): 3,  # a theme by day 7 at 3, 5 and 10 a day
        }
    )
