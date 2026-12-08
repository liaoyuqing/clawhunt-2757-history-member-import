"""Polling contract for asynchronous import jobs.

The contract is fixed by the work order: at most **60 attempts**, **2 seconds**
apart, and a clear failure when the budget is exhausted. Both values stay
overridable (environment or explicit arguments) so an E2E run does not have to
wait two minutes, while production keeps the documented defaults.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable

DEFAULT_MAX_ATTEMPTS = 60
DEFAULT_INTERVAL_SECONDS = 2.0
TERMINAL_STATUSES = frozenset({"succeeded", "failed"})


def default_max_attempts() -> int:
    return int(os.environ.get("IMPORT_POLL_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS))


def default_interval_seconds() -> float:
    return float(os.environ.get("IMPORT_POLL_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS))


class ImportTimeoutError(RuntimeError):
    """Raised when the job is still running after the polling budget."""


def poll_import_job(
    fetch_status: Callable[[str], dict],
    job_id: str,
    *,
    max_attempts: int | None = None,
    interval_seconds: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Poll *job_id* until it reaches a terminal status or the budget runs out.

    Returns the last snapshot on success and raises :class:`ImportTimeoutError`
    with the attempt count, interval and last observed status when the budget
    is exhausted. It never waits forever and never hides a stuck job.
    """
    attempts_budget = DEFAULT_MAX_ATTEMPTS if max_attempts is None else max_attempts
    interval = DEFAULT_INTERVAL_SECONDS if interval_seconds is None else interval_seconds
    if attempts_budget < 1:
        raise ValueError("max_attempts 必须 >= 1")

    last: dict = {"status": "unknown"}
    for attempt in range(1, attempts_budget + 1):
        last = fetch_status(job_id)
        if last.get("status") in TERMINAL_STATUSES:
            return last
        if attempt < attempts_budget:
            sleep(interval)

    progress = last.get("progress") or {}
    raise ImportTimeoutError(
        "导入任务轮询超时：已轮询 {attempts} 次，间隔 {interval}s，任务 {job_id} 最后状态={status}"
        "（进度 {processed}/{total} 行）。请检查 S2-IMP 导入服务或调大 IMPORT_POLL_MAX_ATTEMPTS。".format(
            attempts=attempts_budget,
            interval=interval,
            job_id=job_id,
            status=last.get("status"),
            processed=progress.get("processed_rows", 0),
            total=progress.get("total_rows", 0),
        )
    )
