"""Tests for celery_app.py: when a submission is tried again, and what it gets when that doesn't help."""

from unittest.mock import patch

import pytest
from celery.exceptions import Retry

import celery_app
import receiver
from shared.dtos import TestsExecutionLogDTO

_task = celery_app.process_submission


@pytest.fixture
def run(monkeypatch):
    """Runs the task as its try number `retries`, with grading failing with `error`."""
    saved = []

    def run(error, retries):
        monkeypatch.setattr(receiver, "__update_submission_status", lambda *a: None)
        monkeypatch.setattr(receiver, "__post_exec_log", lambda subm, result: saved.append((subm, result)))
        _task.push_request(retries=retries, called_directly=False)
        try:
            with patch.object(receiver, "ejecutar", side_effect=error), \
                 patch.object(_task, "retry", return_value=Retry()):
                _task.run("7 c_std11")
        finally:
            _task.pop_request()
        return saved

    return run


def test_a_failure_is_tried_again(run):
    for error, retries in [(ValueError("x"), 2), (receiver.RunnerCrashed("x"), 0), (receiver.RunnerUnavailable("x"), 2)]:
        with pytest.raises(Retry):
            run(error, retries)


def test_after_the_last_try_the_student_gets_a_result(run):
    [(subm, result)] = run(ValueError("x"), 3)
    assert subm == "7"
    assert TestsExecutionLogDTO(**result).tests_execution_result_status == "ERROR"
    assert result["tests_execution_exit_message"] == celery_app.NOT_GRADED_MESSAGE


def test_a_program_that_takes_the_runner_down_is_tried_twice(run):
    [(_, result)] = run(receiver.RunnerCrashed("x"), 1)
    assert result["tests_execution_exit_message"] == celery_app.CRASHED_MESSAGE


def test_without_a_runner_the_submission_is_left_for_the_api_to_resend(run):
    with pytest.raises(receiver.RunnerUnavailable):
        run(receiver.RunnerUnavailable("x"), 3)


def test_messages_fit_in_the_database():
    assert max(len(celery_app.CRASHED_MESSAGE), len(celery_app.NOT_GRADED_MESSAGE)) <= 255
