import json

import httpx
import pytest

from lizard import ConflictError, Lizard, SharedVolume

AUTH = {"api_key": "liz_test", "api_url": "https://api.test"}
ATT = {"id": "satt1", "volumeId": "svol1", "sandboxId": "sb1", "path": "/mnt/team", "readOnly": True, "mounted": True, "createdAt": "t"}
VOL = {"id": "svol1", "name": "team", "projectId": "p1", "region": "us-east-1", "sizeGb": 20, "createdAt": "t", "attachments": [ATT]}


@pytest.fixture
def api(monkeypatch):
    calls, answer = [], {"status": 200, "body": VOL}

    def request(method, url, **kw):
        calls.append((method, url, kw.get("json")))
        return httpx.Response(answer["status"], content=json.dumps(answer["body"]))

    monkeypatch.setattr(httpx, "request", request)
    return calls, answer


def test_create_names_the_region(api):
    calls, _ = api
    info = SharedVolume.create("p1", "team", size_gb=20, **AUTH)
    assert calls == [("POST", "https://api.test/api/shared-volumes", {"projectId": "p1", "name": "team", "sizeGb": 20, "region": "us-east-1"})]
    assert info.attachments[0].read_only and info.attachments[0].path == "/mnt/team"


def test_attach_detach_list_delete(api):
    calls, answer = api
    answer["body"] = ATT
    assert SharedVolume.attach("svol1", "sb/1", path="/mnt/team", read_only=True, **AUTH).mounted
    SharedVolume.detach("svol1", "sb/1", **AUTH)
    answer["body"] = {"volumes": [VOL]}
    assert [v.id for v in SharedVolume.list("p1", **AUTH)] == ["svol1"]
    SharedVolume.delete("svol1", **AUTH)
    assert [(m, u) for m, u, _ in calls] == [
        ("POST", "https://api.test/api/sandboxes/sb%2F1/shared-volumes"),
        ("DELETE", "https://api.test/api/sandboxes/sb%2F1/shared-volumes/svol1"),
        ("GET", "https://api.test/api/shared-volumes?projectId=p1"),
        ("DELETE", "https://api.test/api/shared-volumes/svol1"),
    ]


def test_in_use_is_a_conflict(api):
    _, answer = api
    answer.update(status=409, body={"error": "Detach it first", "code": "SHARED_VOLUME_IN_USE"})
    with pytest.raises(ConflictError):
        SharedVolume.delete("svol1", **AUTH)


def test_client_passes_its_project(api, monkeypatch):
    calls, _ = api
    client = Lizard(project="p1", **AUTH)
    monkeypatch.setattr(client, "project_id", lambda: "p1")
    client.shared_volumes.create("team", size_gb=20)
    assert calls[0][2]["projectId"] == "p1"
