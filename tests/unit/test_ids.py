from worker.logic.ids import idempotency_key


def test_idempotency_key_is_deterministic() -> None:
    first = idempotency_key("cam", "p1", "gloves", "violation", "2026-01-01T00:00:00+00:00")
    second = idempotency_key("cam", "p1", "gloves", "violation", "2026-01-01T00:00:00+00:00")
    assert first == second


def test_idempotency_key_changes_with_input() -> None:
    first = idempotency_key("cam", "p1", "gloves", "violation")
    second = idempotency_key("cam", "p1", "mask", "violation")
    assert first != second
