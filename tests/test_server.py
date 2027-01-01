"""runner_server/server.py: what the worker gets back."""

import io
import json

import pytest

import server


@pytest.fixture
def post(monkeypatch, tmp_path):
    cleaned = []
    monkeypatch.setattr(server, "UPLOAD_FOLDER", str(tmp_path))
    monkeypatch.setattr(server.limits, "kill_started", lambda: cleaned.append("processes") or True)
    monkeypatch.setattr(server, "remove_leftovers", lambda: cleaned.append("files"))
    monkeypatch.setattr(server, "remove_ipc", lambda: cleaned.append("ipc"))

    def send(process):
        monkeypatch.setattr(server, "process", process)
        response = server.app.test_client().post("/", data={
            "file": (io.BytesIO(b"x"), "s.tar"), "cflags": "", "lang": "c_std11", "test_mode": "IO"})
        assert cleaned == ["processes", "files", "ipc"]  # in this order: a program could go on writing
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


@pytest.mark.parametrize("nothing_left, in_the_image, restarts", [(True, True, 0), (False, True, 1), (False, False, 0)])
def test_it_restarts_if_a_programs_processes_cannot_be_stopped(monkeypatch, nothing_left, in_the_image, restarts):
    sent = []
    monkeypatch.setattr(server.limits, "kill_started", lambda: nothing_left)
    monkeypatch.setattr(server.limits, "ALONE_IN_CONTAINER", in_the_image)
    monkeypatch.setattr(server, "remove_leftovers", lambda: 0)
    monkeypatch.setattr(server, "remove_ipc", lambda: None)
    monkeypatch.setattr(server.os, "kill", lambda pid, sent_signal: sent.append((pid, sent_signal)))
    server.clean_up()
    assert len(sent) == restarts
