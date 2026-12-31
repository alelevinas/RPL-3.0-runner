"""runner_server/server.py: what the worker gets back."""

import io
import json

import pytest

import server


@pytest.fixture
def post(monkeypatch, tmp_path):
    cleaned = []
    monkeypatch.setattr(server, "UPLOAD_FOLDER", str(tmp_path))
    monkeypatch.setattr(server.limits, "kill_started", lambda: cleaned.append("processes"))
    monkeypatch.setattr(server, "remove_leftovers", lambda: cleaned.append("files"))

    def send(process):
        monkeypatch.setattr(server, "process", process)
        response = server.app.test_client().post("/", data={
            "file": (io.BytesIO(b"x"), "s.tar"), "cflags": "", "lang": "c_std11", "test_mode": "IO"})
        assert cleaned == ["processes", "files"]  # in this order: a program could go on writing
        return response.status_code, json.loads(response.data)

    return send


def test_a_result(post):
    assert post(lambda **_: {"tests_execution_result_status": "OK"}) == (200, {"tests_execution_result_status": "OK"})


def test_a_failure_of_the_grader_is_not_a_result(post):
    def full_disk(**_):
        raise OSError(28, "No space left on device")

    status, answer = post(full_disk)
    assert status == 500
    assert "No space left" in answer["grader_error"]
