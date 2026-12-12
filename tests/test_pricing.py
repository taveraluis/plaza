from app.pricing import line_cost


def test_preferential_example():
    total, error = line_cost(15, 10, 5, 10, 8)
    assert error is None
    assert total == 140


def test_below_minimum_conflict():
    total, error = line_cost(2, 10, 5, 10, 8)
    assert total == 0
    assert error and "Minimum order" in error
