from __future__ import annotations

from wba_tester.io.visa_retry import retry_operation


def test_retry_operation_eventually_succeeds() -> None:
    state = {"count": 0}

    def op() -> int:
        state["count"] += 1
        if state["count"] < 3:
            raise RuntimeError("transient")
        return 42

    result = retry_operation(
        op,
        operation_name="test-op",
        exceptions=(RuntimeError,),
        attempts=3,
        initial_delay_s=0.0,
    )

    assert result == 42
    assert state["count"] == 3
