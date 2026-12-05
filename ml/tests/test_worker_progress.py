"""Progress reporting and cancellation hook of the worker (no database: a fake connection)."""
import os

import pytest

os.environ.setdefault("DATABASE_URL", "postgres://unused")
worker = pytest.importorskip("worker")
from pipeline import run  # noqa: E402


class FakeConn:
    def __init__(self, cancel_after: int | None = None):
        self.calls: list[tuple] = []
        self.cancel_after = cancel_after

    def execute(self, sql, params):
        self.calls.append(params)
        cancel = self.cancel_after is not None and len(self.calls) > self.cancel_after

        class R:
            def fetchone(_self):
                return (cancel,)

        return R()


@pytest.fixture(autouse=True)
def restore_step():
    original = getattr(run, "_orig_step", None) or run.step
    yield
    run.step = original
    run._orig_step = original


def test_progress_follows_known_steps():
    conn = FakeConn()
    worker.install_progress_hook(conn, "job1")
    with run.step("load AOI"):
        pass
    with run.step("fetch before (copernicus)"):
        pass
    with run.step("cloud mask + composite after"):
        pass
    with run.step("rf model"):
        pass
    with run.step("something unknown"):
        pass
    assert [c[0] for c in conn.calls] == [2, 5, 80, 91]
    assert conn.calls[1][1] == "Downloading imagery (before)"


def test_progress_is_monotonic_over_the_real_step_order():
    percents = [p for _, p, _ in worker.STAGES]
    assert percents == sorted(percents)
    assert percents[-1] < 98  # 98 = saving results, 100 = done (set by process())


def test_cancel_raises_at_next_step():
    conn = FakeConn(cancel_after=1)
    worker.install_progress_hook(conn, "job1")
    with run.step("load AOI"):
        pass
    with pytest.raises(worker.Cancelled):
        with run.step("fetch before (copernicus)"):
            pass


def test_hook_survives_database_errors():
    import psycopg

    class Broken:
        def execute(self, *a):
            raise psycopg.OperationalError("db gone")

    worker.install_progress_hook(Broken(), "job1")
    with run.step("indices"):  # must not raise: progress is cosmetic
        pass


def test_installing_twice_does_not_stack_wrappers():
    conn = FakeConn()
    worker.install_progress_hook(conn, "a")
    worker.install_progress_hook(conn, "b")
    with run.step("indices"):
        pass
    assert len(conn.calls) == 1
