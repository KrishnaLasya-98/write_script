"""Tests for the pipeline-state foundation (Step 1).

Covers the five scenarios the user explicitly requested:

  1. Rerunning completed stages = zero API calls.
  2. Interrupted run resumes correctly.
  3. Changed input invalidates downstream stages.
  4. Atomic writes leave no corrupt files.
  5. Stale lock recovery.

Plus focused unit tests for the primitives that make the above work.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from lib.pipeline_state import (
    LOCK_FILENAME,
    ProjectLock,
    ProjectLockError,
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    compute_file_hash,
    compute_inputs_hash,
    invalidate_downstream,
    invalidate_stage,
    list_stage_sentinels,
    read_sentinel,
    sentinel_path,
    stage_is_current,
    write_sentinel,
)


# ─────────────────────────────────────────────────────────────────────────────
# 4. Atomic writes leave no corrupt files
# ─────────────────────────────────────────────────────────────────────────────

class TestAtomicWrites:
    def test_atomic_write_text_creates_file(self, tmp_path: Path) -> None:
        target = tmp_path / "out.txt"
        atomic_write_text(target, "hello")
        assert target.read_text(encoding="utf-8") == "hello"

    def test_atomic_write_text_replaces_existing(self, tmp_path: Path) -> None:
        target = tmp_path / "out.txt"
        atomic_write_text(target, "old")
        atomic_write_text(target, "new")
        assert target.read_text(encoding="utf-8") == "new"

    def test_atomic_write_json_roundtrip(self, tmp_path: Path) -> None:
        target = tmp_path / "out.json"
        obj = {"a": 1, "b": ["x", "y"], "c": None}
        atomic_write_json(target, obj)
        assert json.loads(target.read_text(encoding="utf-8")) == obj

    def test_atomic_write_leaves_no_temp_file(self, tmp_path: Path) -> None:
        """After a successful write, the .tmp scratch file must be gone."""
        target = tmp_path / "out.json"
        atomic_write_json(target, {"ok": True})
        siblings = list(tmp_path.iterdir())
        assert siblings == [target], f"unexpected leftovers: {siblings}"

    def test_atomic_write_no_corrupt_on_mid_write_failure(
        self, tmp_path: Path
    ) -> None:
        """If ``os.write`` fails mid-write, the final path must be untouched."""
        target = tmp_path / "important.json"
        atomic_write_json(target, {"version": 1, "kept": True})
        good_bytes = target.read_bytes()

        real_write = os.write

        def flaky_write(fd, data):
            # Fail every write to simulate disk full / process kill.
            raise OSError("simulated disk full")

        with patch("lib.pipeline_state.os.write", side_effect=flaky_write):
            with pytest.raises(OSError):
                atomic_write_json(target, {"version": 2, "kept": False})

        # The old, good file must remain byte-identical.
        assert target.read_bytes() == good_bytes

        # The .tmp file, if any survived, must not have replaced the target.
        # atomic_write catches nothing, so a .tmp may exist; the crucial
        # invariant is that ``target`` is not corrupt.
        # But make sure no *other* files were installed either.
        installed = {p.name for p in tmp_path.iterdir()}
        assert "important.json" in installed

    def test_atomic_write_binary_roundtrip(self, tmp_path: Path) -> None:
        target = tmp_path / "blob.bin"
        payload = os.urandom(4096)
        atomic_write_bytes(target, payload)
        assert target.read_bytes() == payload


# ─────────────────────────────────────────────────────────────────────────────
# Input hashing (used by scenarios 1, 2, 3)
# ─────────────────────────────────────────────────────────────────────────────

class TestInputHashing:
    def test_same_inputs_same_hash(self, tmp_path: Path) -> None:
        f = tmp_path / "in.json"
        atomic_write_json(f, {"k": 1})
        inputs = {"src": f, "mode": "LIVE", "list": [1, 2, 3]}
        h1 = compute_inputs_hash(inputs, file_keys={"src"})
        h2 = compute_inputs_hash(inputs, file_keys={"src"})
        assert h1 == h2

    def test_changing_a_scalar_changes_hash(self, tmp_path: Path) -> None:
        f = tmp_path / "in.json"
        atomic_write_json(f, {"k": 1})
        h1 = compute_inputs_hash({"src": f, "mode": "LIVE"}, file_keys={"src"})
        h2 = compute_inputs_hash({"src": f, "mode": "DRY_RUN"}, file_keys={"src"})
        assert h1 != h2

    def test_changing_file_content_changes_hash(self, tmp_path: Path) -> None:
        f = tmp_path / "in.json"
        atomic_write_json(f, {"k": 1})
        h1 = compute_inputs_hash({"src": f}, file_keys={"src"})
        atomic_write_json(f, {"k": 2})
        h2 = compute_inputs_hash({"src": f}, file_keys={"src"})
        assert h1 != h2

    def test_missing_file_deterministic_marker(self, tmp_path: Path) -> None:
        missing = tmp_path / "nope.json"
        hh = compute_file_hash(missing)
        assert hh.startswith("missing:"), hh
        # Same missing path → same marker across calls.
        assert compute_file_hash(missing) == hh

    def test_dict_key_order_is_ignored(self, tmp_path: Path) -> None:
        # dict ordering does not affect the hash
        h1 = compute_inputs_hash({"a": 1, "b": 2})
        h2 = compute_inputs_hash({"b": 2, "a": 1})
        assert h1 == h2

    def test_path_hash_is_platform_stable(self, tmp_path: Path) -> None:
        f = tmp_path / "sub" / "file.json"
        f.parent.mkdir()
        atomic_write_json(f, {"k": 1})
        # Feeding the same file via Path and str should produce the same hash
        # because we normalize to POSIX and hash content.
        h1 = compute_inputs_hash({"src": f}, file_keys={"src"})
        h2 = compute_inputs_hash({"src": Path(str(f))}, file_keys={"src"})
        assert h1 == h2


# ─────────────────────────────────────────────────────────────────────────────
# Stage sentinels (used by scenarios 1, 2, 3)
# ─────────────────────────────────────────────────────────────────────────────

class TestSentinels:
    def test_stage_not_current_when_missing(self, tmp_path: Path) -> None:
        assert stage_is_current(tmp_path, "chapter", "any-hash") is False

    def test_stage_current_after_write(self, tmp_path: Path) -> None:
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        assert stage_is_current(tmp_path, "chapter", "h1") is True

    def test_stage_not_current_after_input_change(self, tmp_path: Path) -> None:
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        assert stage_is_current(tmp_path, "chapter", "h2") is False

    def test_failed_sentinel_is_not_current(self, tmp_path: Path) -> None:
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="failed")
        assert stage_is_current(tmp_path, "chapter", "h1") is False

    def test_required_outputs_missing_forces_rerun(self, tmp_path: Path) -> None:
        out = tmp_path / "renders" / "final.mp4"
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        assert (
            stage_is_current(
                tmp_path, "chapter", "h1", required_outputs=[out]
            )
            is False
        )
        out.parent.mkdir(parents=True)
        out.write_bytes(b"x")
        assert (
            stage_is_current(
                tmp_path, "chapter", "h1", required_outputs=[out]
            )
            is True
        )

    def test_sentinel_write_is_atomic(self, tmp_path: Path) -> None:
        """Sentinel writes must not corrupt an existing sentinel on failure."""
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        good = sentinel_path(tmp_path, "chapter").read_bytes()

        def flaky_write(fd, data):
            raise OSError("simulated failure")

        with patch("lib.pipeline_state.os.write", side_effect=flaky_write):
            with pytest.raises(OSError):
                write_sentinel(
                    tmp_path, "chapter", inputs_hash="h2", status="completed"
                )
        assert sentinel_path(tmp_path, "chapter").read_bytes() == good

    def test_corrupt_sentinel_is_treated_as_missing(self, tmp_path: Path) -> None:
        # A malformed on-disk sentinel should not crash the reader.
        p = sentinel_path(tmp_path, "chapter")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{ not valid json", encoding="utf-8")
        assert read_sentinel(tmp_path, "chapter") is None
        assert stage_is_current(tmp_path, "chapter", "h1") is False


# ─────────────────────────────────────────────────────────────────────────────
# 3. Changed input invalidates downstream stages
# ─────────────────────────────────────────────────────────────────────────────

class TestDownstreamInvalidation:
    def test_invalidate_stage_removes_target(self, tmp_path: Path) -> None:
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        assert invalidate_stage(tmp_path, "chapter") is True
        assert read_sentinel(tmp_path, "chapter") is None

    def test_invalidate_stage_returns_false_for_missing(self, tmp_path: Path) -> None:
        assert invalidate_stage(tmp_path, "chapter") is False

    def test_downstream_invalidation_removes_target_and_after(
        self, tmp_path: Path
    ) -> None:
        stages = ["extract", "plan", "sections", "stitch", "chapter_qa"]
        for s in stages:
            write_sentinel(tmp_path, s, inputs_hash="h", status="completed")

        removed = invalidate_downstream(tmp_path, "sections", stages)
        assert removed == ["sections", "stitch", "chapter_qa"]

        # Upstream stages must survive.
        for s in ("extract", "plan"):
            assert read_sentinel(tmp_path, s) is not None
        # Downstream stages must be gone.
        for s in ("sections", "stitch", "chapter_qa"):
            assert read_sentinel(tmp_path, s) is None

    def test_downstream_invalidation_unknown_stage_is_noop(
        self, tmp_path: Path
    ) -> None:
        write_sentinel(tmp_path, "chapter", inputs_hash="h1", status="completed")
        assert invalidate_downstream(tmp_path, "not_a_stage", ["chapter"]) == []
        assert read_sentinel(tmp_path, "chapter") is not None

    def test_input_change_makes_downstream_stale(self, tmp_path: Path) -> None:
        """The composed scenario: input file changes → sentinel becomes stale."""
        src = tmp_path / "src.json"
        atomic_write_json(src, {"k": 1})

        h_before = compute_inputs_hash({"src": src}, file_keys={"src"})
        write_sentinel(tmp_path, "chapter", inputs_hash=h_before, status="completed")
        assert stage_is_current(tmp_path, "chapter", h_before) is True

        # Mutate the input.
        atomic_write_json(src, {"k": 2})
        h_after = compute_inputs_hash({"src": src}, file_keys={"src"})

        assert h_after != h_before
        assert stage_is_current(tmp_path, "chapter", h_after) is False


# ─────────────────────────────────────────────────────────────────────────────
# 5. Stale lock recovery
# ─────────────────────────────────────────────────────────────────────────────

class TestProjectLock:
    def test_acquire_release(self, tmp_path: Path) -> None:
        lock = ProjectLock(tmp_path)
        lock.acquire()
        try:
            assert (tmp_path / LOCK_FILENAME).is_file()
        finally:
            lock.release()
        assert not (tmp_path / LOCK_FILENAME).is_file()

    def test_context_manager_releases_on_exception(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError):
            with ProjectLock(tmp_path):
                raise RuntimeError("boom")
        # Lock must be released even though the body raised.
        assert not (tmp_path / LOCK_FILENAME).is_file()

    def test_double_acquire_fails_when_fresh(self, tmp_path: Path) -> None:
        lock = ProjectLock(tmp_path)
        lock.acquire()
        try:
            # Second acquisition by a different lock instance must fail
            # (fresh lock owned by our own PID → cannot be stolen).
            other = ProjectLock(tmp_path)
            with pytest.raises(ProjectLockError):
                other.acquire()
        finally:
            lock.release()

    def test_stale_lock_recovered_by_time(self, tmp_path: Path) -> None:
        """A lock older than ``stale_after_seconds`` is auto-cleared."""
        # Plant a very old lock owned by a fake PID on a foreign host.
        payload = {
            "version": "1.0",
            "pid": 999999,  # unlikely to be a real running PID
            "host": "some-other-host-that-is-not-us",
            "acquired_at": 0.0,  # epoch → obviously stale
            "stage_hint": "sections",
        }
        (tmp_path / LOCK_FILENAME).write_text(
            json.dumps(payload), encoding="utf-8"
        )

        lock = ProjectLock(tmp_path, stale_after_seconds=1.0)
        lock.acquire()
        try:
            info = lock.read_info()
            assert info is not None
            assert info.pid == os.getpid()
        finally:
            lock.release()

    def test_stale_lock_recovered_when_pid_dead(self, tmp_path: Path) -> None:
        """A same-host lock whose PID is dead is auto-cleared even if fresh."""
        # Spawn a short-lived child, capture its PID, wait for it to exit,
        # then plant a lock file claiming to belong to that (now dead) PID.
        proc = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.exit(0)"],
        )
        proc.wait(timeout=10)
        dead_pid = proc.pid
        assert dead_pid > 0

        import socket as _socket
        payload = {
            "version": "1.0",
            "pid": dead_pid,
            "host": _socket.gethostname(),  # same host → PID liveness is checked
            "acquired_at": time.time(),  # fresh by time
            "stage_hint": "sections",
        }
        (tmp_path / LOCK_FILENAME).write_text(
            json.dumps(payload), encoding="utf-8"
        )

        # Even without the time threshold, a dead same-host PID is stale.
        lock = ProjectLock(tmp_path, stale_after_seconds=99999)
        lock.acquire()
        try:
            info = lock.read_info()
            assert info is not None
            assert info.pid == os.getpid()
        finally:
            lock.release()

    def test_fresh_foreign_host_lock_is_not_stolen(self, tmp_path: Path) -> None:
        """A lock owned by another host cannot be stolen just because we
        can't observe its PID — we can't tell it's dead."""
        payload = {
            "version": "1.0",
            "pid": 999999,
            "host": "some-other-host",
            "acquired_at": time.time(),  # very fresh
            "stage_hint": "sections",
        }
        (tmp_path / LOCK_FILENAME).write_text(
            json.dumps(payload), encoding="utf-8"
        )

        lock = ProjectLock(tmp_path, stale_after_seconds=99999)
        with pytest.raises(ProjectLockError):
            lock.acquire()

    def test_release_without_acquire_is_safe(self, tmp_path: Path) -> None:
        # Should not raise even if we never acquired.
        ProjectLock(tmp_path).release()


# ─────────────────────────────────────────────────────────────────────────────
# 1 + 2. run_chapter_with_stages integration:
#         (1) rerun = zero API calls
#         (2) interrupted run resumes correctly
# ─────────────────────────────────────────────────────────────────────────────
#
# We patch the underlying ``run_chapter`` so the tests exercise only the
# resumability logic. The stub records how many times it was invoked — that
# is our proxy for "API calls".

class _RunChapterStub:
    """Callable stub matching the ``run_chapter`` signature."""

    def __init__(self, project_dir: Path, *, succeed: bool = True) -> None:
        self.project_dir = Path(project_dir)
        self.succeed = succeed
        self.call_count = 0
        self.last_kwargs: dict = {}

    def __call__(self, **kwargs) -> dict:
        self.call_count += 1
        self.last_kwargs = kwargs

        # Emulate the real ``run_chapter`` outputs.
        renders = self.project_dir / "renders"
        meta = self.project_dir / "meta"
        renders.mkdir(parents=True, exist_ok=True)
        meta.mkdir(parents=True, exist_ok=True)

        if self.succeed:
            (renders / "final_chapter.mp4").write_bytes(b"fake mp4")
            report = {
                "success": True,
                "final_chapter_mp4": str(renders / "final_chapter.mp4"),
                "api_calls": 7,
                "cost_usd": 0.42,
                "blockers": [],
                "sections": [],
            }
        else:
            report = {
                "success": False,
                "final_chapter_mp4": None,
                "api_calls": 3,
                "cost_usd": 0.0,
                "blockers": ["boom"],
                "sections": [],
            }
        (meta / "chapter_report.json").write_text(
            json.dumps(report), encoding="utf-8"
        )
        return report


@pytest.fixture
def fake_inputs(tmp_path: Path) -> dict:
    """Create fake textbook + plan JSON files under ``tmp_path/inputs``."""
    inp = tmp_path / "inputs"
    inp.mkdir()
    textbook = inp / "textbook_lesson.json"
    plan = inp / "teaching_plan.json"
    atomic_write_json(textbook, {"lesson": {"id": "L1", "title": "Lesson 1"}})
    atomic_write_json(plan, {"sections": [{"id": "s1", "title": "S1"}]})
    return {
        "textbook_lesson_path": textbook,
        "teaching_plan_path": plan,
        "project_dir": tmp_path / "project",
    }


class TestRunChapterWithStagesIntegration:
    def test_first_run_writes_sentinel(self, fake_inputs: dict) -> None:
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            report = chapter_runner.run_chapter_with_stages(**fake_inputs)

        assert stub.call_count == 1
        assert report["success"] is True
        sentinel = read_sentinel(fake_inputs["project_dir"], "chapter")
        assert sentinel is not None
        assert sentinel["status"] == "completed"
        assert sentinel["inputs_hash"] == report["inputs_hash"]

    def test_rerun_with_completed_sentinel_is_zero_calls(
        self, fake_inputs: dict
    ) -> None:
        """Scenario 1: rerunning completed stages = zero API calls."""
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            r1 = chapter_runner.run_chapter_with_stages(**fake_inputs)
            r2 = chapter_runner.run_chapter_with_stages(**fake_inputs)

        assert stub.call_count == 1, (
            f"run_chapter should be called exactly once, but was called "
            f"{stub.call_count} times"
        )
        assert r2["resumed_from_sentinel"] is True
        assert r2["api_calls"] == 0
        # The cached report is returned intact aside from resume markers.
        assert r2["final_chapter_mp4"] == r1["final_chapter_mp4"]

    def test_rerun_after_output_deleted_re_executes(
        self, fake_inputs: dict
    ) -> None:
        """If someone deletes the final mp4, the sentinel is not enough —
        we must re-run to regenerate it."""
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)
            assert stub.call_count == 1

            (fake_inputs["project_dir"] / "renders" / "final_chapter.mp4").unlink()

            chapter_runner.run_chapter_with_stages(**fake_inputs)
        assert stub.call_count == 2

    def test_changed_input_invalidates(self, fake_inputs: dict) -> None:
        """Scenario 3: changed input invalidates downstream stages
        (verified through the wrapper, not just the primitive)."""
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)
            assert stub.call_count == 1

            # Mutate the input file.
            atomic_write_json(
                fake_inputs["teaching_plan_path"],
                {"sections": [{"id": "s1", "title": "S1 v2"}]},
            )

            chapter_runner.run_chapter_with_stages(**fake_inputs)
        assert stub.call_count == 2

    def test_failed_run_does_not_short_circuit_next(
        self, fake_inputs: dict
    ) -> None:
        """Scenario 2 part A: an interrupted / failed run must not create
        a *completed* sentinel — the next run must re-execute."""
        from lib.educational_chapter import chapter_runner

        stub_fail = _RunChapterStub(fake_inputs["project_dir"], succeed=False)
        with patch.object(chapter_runner, "run_chapter", stub_fail):
            report = chapter_runner.run_chapter_with_stages(**fake_inputs)
            assert report["success"] is False

        sentinel = read_sentinel(fake_inputs["project_dir"], "chapter")
        assert sentinel is not None
        assert sentinel["status"] == "failed"

        # Second attempt, this time succeeding, must actually run.
        stub_ok = _RunChapterStub(fake_inputs["project_dir"], succeed=True)
        with patch.object(chapter_runner, "run_chapter", stub_ok):
            report = chapter_runner.run_chapter_with_stages(**fake_inputs)
        assert stub_ok.call_count == 1
        assert report["success"] is True

    def test_interrupt_between_runs_resumes(self, fake_inputs: dict) -> None:
        """Scenario 2 part B: simulate a kill between runs, verify the second
        run picks up the completed sentinel with no work."""
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)

        # Simulate a runner death: the stale lock file is left behind, but
        # the sentinel was already written before the death.
        lock_path = fake_inputs["project_dir"] / LOCK_FILENAME
        lock_path.write_text(
            json.dumps({
                "version": "1.0",
                "pid": 999999,
                "host": "some-other-host",
                "acquired_at": 0.0,  # epoch → stale
                "stage_hint": "chapter",
            }),
            encoding="utf-8",
        )

        # The next invocation should recover the stale lock and short-circuit
        # via the sentinel.
        stub_after = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub_after):
            report = chapter_runner.run_chapter_with_stages(
                **fake_inputs,
                stale_lock_seconds=1.0,
            )

        assert stub_after.call_count == 0, "should have short-circuited via sentinel"
        assert report["resumed_from_sentinel"] is True

    def test_force_flag_re_executes(self, fake_inputs: dict) -> None:
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)
            chapter_runner.run_chapter_with_stages(**fake_inputs, force=True)
        assert stub.call_count == 2

    def test_retry_stages_argument_re_executes(self, fake_inputs: dict) -> None:
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)
            chapter_runner.run_chapter_with_stages(
                **fake_inputs, retry_stages=["chapter"]
            )
        assert stub.call_count == 2


class TestStatusReport:
    def test_get_pipeline_status_before_first_run(self, tmp_path: Path) -> None:
        from lib.educational_chapter.chapter_runner import get_pipeline_status
        report = get_pipeline_status(tmp_path)
        assert report["sentinels"] == []
        assert report["lock"] is None
        assert report["outputs_present"] == {
            "final_chapter_mp4": False,
            "chapter_report": False,
        }

    def test_get_pipeline_status_after_run(self, fake_inputs: dict) -> None:
        from lib.educational_chapter import chapter_runner

        stub = _RunChapterStub(fake_inputs["project_dir"])
        with patch.object(chapter_runner, "run_chapter", stub):
            chapter_runner.run_chapter_with_stages(**fake_inputs)

        report = chapter_runner.get_pipeline_status(fake_inputs["project_dir"])
        stages = {s["stage"]: s for s in report["sentinels"]}
        assert "chapter" in stages
        assert stages["chapter"]["status"] == "completed"
        assert report["outputs_present"]["final_chapter_mp4"] is True
        assert report["outputs_present"]["chapter_report"] is True


# ─────────────────────────────────────────────────────────────────────────────
# list_stage_sentinels (used by ``status`` CLI)
# ─────────────────────────────────────────────────────────────────────────────

class TestListSentinels:
    def test_empty_project(self, tmp_path: Path) -> None:
        assert list_stage_sentinels(tmp_path) == []

    def test_lists_all_sentinels(self, tmp_path: Path) -> None:
        write_sentinel(tmp_path, "extract", inputs_hash="h", status="completed")
        write_sentinel(tmp_path, "plan", inputs_hash="h", status="failed")
        listed = {s["stage"]: s for s in list_stage_sentinels(tmp_path)}
        assert set(listed) == {"extract", "plan"}
        assert listed["extract"]["status"] == "completed"
        assert listed["plan"]["status"] == "failed"

    def test_reports_unreadable_sentinel(self, tmp_path: Path) -> None:
        p = sentinel_path(tmp_path, "chapter")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{ oops", encoding="utf-8")
        listed = list_stage_sentinels(tmp_path)
        assert len(listed) == 1
        assert listed[0]["status"] == "unreadable"


# ─────────────────────────────────────────────────────────────────────────────
# Skip helpers
# ─────────────────────────────────────────────────────────────────────────────

# All tests above are pure-Python and cross-platform. The subprocess-based
# dead-PID test requires the ability to spawn a Python interpreter; skip
# if that ever fails.

def test_platform_matches_expected() -> None:
    # Tiny smoke check that platform detection is functional; the lock code
    # branches on this.
    assert platform.system() in {"Windows", "Linux", "Darwin"}
