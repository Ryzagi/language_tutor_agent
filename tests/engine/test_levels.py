from coach.engine.levels import Level, above, below


def test_levels_are_ordered_and_labelled():
    assert [lv.label for lv in Level] == ["A0", "A1", "A2", "B1", "B2", "C1", "C2"]
    assert Level.A2 < Level.B1


def test_neighbours_stop_at_the_ends():
    assert below(Level.A0) is None
    assert below(Level.B1) is Level.A2
    assert above(Level.C2) is None
    assert above(Level.B1) is Level.B2
