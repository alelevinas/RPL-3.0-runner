"""runner_server/server.py: what the worker gets back."""

import io
import json
import runpy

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


@pytest.mark.parametrize("nothing_left, restarts", [(True, 0), (False, 1)])
def test_a_clean_up_that_fails_keeps_the_result_and_still_restarts(post, monkeypatch, nothing_left, restarts):
    sent = []
    monkeypatch.setattr(server.limits, "kill_started", lambda: nothing_left)
    monkeypatch.setattr(server.limits, "ALONE_IN_CONTAINER", True)
    monkeypatch.setattr(server, "remove_leftovers", lambda: 1 / 0)
    monkeypatch.setattr(server.os, "kill", lambda pid, sent_signal: sent.append((pid, sent_signal)))
    monkeypatch.setattr(server, "process", lambda **_: {"ok": 1})
    response = server.app.test_client().post("/", data={
        "file": (io.BytesIO(b"x"), "s.tar"), "cflags": "", "lang": "c_std11", "test_mode": "IO"})
    assert (response.status_code, json.loads(response.data)) == (200, {"ok": 1})
    assert len(sent) == restarts


@pytest.mark.parametrize("in_the_image, parent, alone", [("1", 1, True), ("1", 50, False), (None, 1, False)])
def test_only_the_image_stops_every_process(monkeypatch, in_the_image, parent, alone):
    """A program started in the background can have 1 as its parent on any computer."""
    import limits

    sent = []
    monkeypatch.setattr(server.os, "kill", lambda *args: sent.append(args))
    monkeypatch.setattr(server.os, "killpg", lambda *args: sent.append(args))
    monkeypatch.setattr(server.os, "getppid", lambda: parent)
    monkeypatch.setattr(limits, "_started_pids", lambda *_, **__: [])
    monkeypatch.setattr("leftovers.remove_leftovers", lambda: 0)
    monkeypatch.setattr("leftovers.remove_ipc", lambda: None)
    monkeypatch.delenv("RPL_RUNNER_CONTAINER", raising=False)
    if in_the_image:
        monkeypatch.setenv("RPL_RUNNER_CONTAINER", in_the_image)
    monkeypatch.setattr(limits, "ALONE_IN_CONTAINER", False)  # put back at the end
    runpy.run_path(server.__file__, run_name="server_again")
    assert limits.ALONE_IN_CONTAINER == alone
    assert bool(sent) == alone
