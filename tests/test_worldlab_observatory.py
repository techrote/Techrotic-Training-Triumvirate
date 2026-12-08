"""Actual local HTTP, projection separation, manual control and authoring."""

from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from techrotic_training_triumvirate.schemas import canonical_json, content_hash
from techrotic_training_triumvirate.worldlab.model import Scenario
from techrotic_training_triumvirate.worldlab.observatory import (
    ObservatoryError,
    ObservatoryServer,
    ObservatorySession,
    create_server,
)
from techrotic_training_triumvirate.worldlab.replay import ReplayError


def authored_world() -> Scenario:
    """Fresh public experiment with an off-screen environmental canary."""
    return Scenario.from_dict(
        {
            "schema": "ttt.worldlab.scenario",
            "version": 1,
            "generator_version": "worldlab-scenarios-v1",
            "id": "author-test",
            "title": "Quiet crossing",
            "description": "Publicly authored test world.",
            "seed": 7319,
            "width": 8,
            "height": 6,
            "max_ticks": 30,
            "cells": [
                {
                    "position": [x, y],
                    "terrain": "plains",
                    "resources": {},
                    "hazard": "clear",
                }
                for y in range(6)
                for x in range(8)
            ],
            "units": [
                {
                    "id": "worker",
                    "name": "Fen",
                    "role": "engineer",
                    "position": [0, 0],
                    "max_energy": 12,
                    "energy": 12,
                    "capacity": 4,
                    "cargo": {},
                }
            ],
            "objectives": [
                {
                    "id": "beacon",
                    "name": "Far beacon",
                    "position": [7, 5],
                    "kind": "beacon",
                    "requires": {},
                    "work_required": 3,
                    "required_workers": 1,
                    "required_capability": "work",
                    "prerequisites": [],
                    "deadline": None,
                }
            ],
            "events": [
                {
                    "id": "hidden-delta-canary",
                    "tick": 1,
                    "kind": "hazard",
                    "positions": [[6, 5]],
                    "value": "storm",
                    "announcement": None,
                }
            ],
        }
    )


def session() -> ObservatorySession:
    return ObservatorySession(
        scenario=authored_world(), source_revision="working-tree"
    )


@pytest.fixture
def server() -> Iterator[ObservatoryServer]:
    with create_server(session(), port=0) as instance:
        thread = threading.Thread(target=instance.serve_forever, daemon=True)
        thread.start()
        try:
            yield instance
        finally:
            instance.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


def request(
    server: ObservatoryServer,
    path: str,
    *,
    body: object | None = None,
    raw: str | None = None,
    headers: dict[str, str] | None = None,
    token: bool = True,
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_port, timeout=5
    )
    request_headers = dict(headers or {})
    method = "GET"
    encoded = None
    if body is not None or raw is not None:
        method = "POST"
        encoded = (
            raw if raw is not None else json.dumps(body)
        ).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
        if token:
            request_headers.setdefault("X-Worldlab-Token", server.csrf_token)
    try:
        connection.request(
            method, path, body=encoded, headers=request_headers
        )
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def test_commander_surface_excludes_hidden_event_and_schedule() -> None:
    run = session()
    run.step([])
    commander = run.snapshot("commander")
    observer = run.snapshot("observer")
    assert "hidden-delta-canary" not in canonical_json(commander)
    assert "scheduled_events" not in canonical_json(commander)
    assert all(
        event["visibility"] == "commander"
        for event in commander["recent_events"]
    )
    assert any(
        event["visibility"] == "observer"
        for event in observer["recent_events"]
    )
    assert "hidden-delta-canary" in canonical_json(observer)
    assert commander["controller"]["model_execution"] is False


def test_controller_input_is_only_authority_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from techrotic_training_triumvirate.worldlab.policies import ScriptedCommander

    original = ScriptedCommander.decide
    seen: list[object] = []

    def spy(self: ScriptedCommander, observation: object) -> Any:
        seen.append(observation)
        return original(self, observation)

    monkeypatch.setattr(ScriptedCommander, "decide", spy)
    run = session()
    expected = run.authority.commander_observation()
    run.snapshot("observer")
    run.step()
    assert seen == [expected]
    assert "scheduled_events" not in canonical_json(seen)
    assert "hidden-delta-canary" not in canonical_json(seen)


def test_failed_authoring_is_transactional_and_text_is_inert() -> None:
    run = session()
    run.step([])
    before = run.export_replay()
    invalid = run.scenario_document()
    invalid["cells"] = []
    with pytest.raises(ValueError):
        run.apply_scenario(invalid)
    assert run.export_replay() == before
    valid = run.scenario_document()
    valid["title"] = "<script>not executed</script>"
    changed = run.apply_scenario(valid)
    assert changed["tick"] == 0
    assert changed["scenario"]["title"] == valid["title"]


def test_replay_import_verifies_before_replace_and_seek_is_read_only() -> None:
    run = session()
    run.step([])
    run.step([])
    archive = run.export_replay()
    invalid = run.export_replay()
    invalid["final_state_hash"] = "0" * 64
    with pytest.raises(ReplayError):
        run.load_replay(invalid)
    assert run.export_replay() == archive
    run.load_replay(archive)
    assert run.snapshot()["replay"]["verification"]["verified"] is True
    assert run.seek(0)["tick"] == 0
    assert run.seek(1)["tick"] == 1
    with pytest.raises(ObservatoryError, match="read-only"):
        run.step([])
    assert run.export_replay() == archive
    with pytest.raises(ObservatoryError):
        run.seek(True)


def test_exported_documents_are_detached() -> None:
    run = session()
    document = run.scenario_document()
    document["title"] = "mutated"
    snapshot = run.snapshot()
    snapshot["world"]["units"].clear()
    assert run.scenario_document()["title"] != "mutated"
    assert run.snapshot()["world"]["units"]


def test_http_assets_and_state_have_cache_and_origin_protections(
    server: ObservatoryServer,
) -> None:
    for path in ("/", "/app.js", "/app.css", "/api/state"):
        status, headers, content = request(server, path)
        assert status == 200
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert content
    status, _, body = request(server, "/api/state")
    state = json.loads(body)
    assert state["csrf_token"] == server.csrf_token
    assert state["view"] == "commander"
    assert b"scheduled_events" not in body


@pytest.mark.parametrize(
    "headers,token",
    [
        ({}, False),
        ({"X-Worldlab-Token": "wrong"}, True),
        ({"Origin": "https://malicious.invalid"}, True),
        ({"Origin": "null"}, True),
        ({"Host": "malicious.invalid"}, True),
        ({"Sec-Fetch-Site": "cross-site"}, True),
    ],
)
def test_cross_origin_or_unauthenticated_mutation_has_no_effect(
    server: ObservatoryServer, headers: dict[str, str], token: bool
) -> None:
    before = content_hash(server.session.authority.private_snapshot())
    status, _, _ = request(
        server,
        "/api/step",
        body={"mode": "manual", "actions": []},
        headers=headers,
        token=token,
    )
    assert status == 403
    assert content_hash(server.session.authority.private_snapshot()) == before


def test_http_step_returns_no_privileged_frame(
    server: ObservatoryServer,
) -> None:
    status, _, payload = request(
        server, "/api/step", body={"mode": "manual", "actions": []}
    )
    assert status == 200
    assert json.loads(payload) == {"ok": True}
    _, _, data = request(server, "/api/state")
    state = json.loads(data)
    assert state["tick"] == 1
    assert "hidden-delta-canary" not in data.decode()
    assert state["last_decision"]["source"]["kind"] == "manual"


@pytest.mark.parametrize(
    "raw",
    [
        '{"mode":"manual","mode":"scripted","actions":[]}',
        '{"mode":"manual","actions":[],"shell":"execute"}',
        '{"mode":"scripted","actions":[{}]}',
        '{"mode":"manual","actions":NaN}',
    ],
)
def test_ambiguous_http_inputs_do_not_advance(
    server: ObservatoryServer, raw: str
) -> None:
    status, _, _ = request(server, "/api/step", raw=raw)
    assert status == 400
    assert server.session.authority.tick == 0


def test_static_traversal_and_observer_query_ambiguity_refuse(
    server: ObservatoryServer,
) -> None:
    for path in ("/../README.md", "/%2e%2e/README.md", "/.git/config"):
        assert request(server, path)[0] == 404
    assert request(
        server, "/api/state?view=observer&view=commander"
    )[0] == 400
    assert request(
        server, "/api/state", headers={"Host": "malicious.invalid"}
    )[0] == 403


def test_validation_is_read_only_and_keeps_duplicate_detection(
    server: ObservatoryServer,
) -> None:
    document = server.session.scenario_document()
    status, _, _ = request(
        server, "/api/scenario/validate", body={"scenario": document}
    )
    assert status == 200
    assert server.session.authority.tick == 0
    malformed = canonical_json(document).replace(
        '"version":1', '"version":1,"version":1'
    )
    status, _, _ = request(
        server, "/api/scenario/validate", body={"scenario": malformed}
    )
    assert status == 400
    assert server.session.scenario_document() == document


def test_direct_replay_import_and_seek_use_actual_http(
    server: ObservatoryServer,
) -> None:
    request(server, "/api/step", body={"mode": "manual", "actions": []})
    _, _, archive = request(server, "/api/replay")
    assert request(
        server, "/api/replay/import", raw=archive.decode()
    )[0] == 200
    assert server.session.replay_mode
    assert request(
        server, "/api/replay/seek", body={"cursor": 0}
    )[0] == 200
    assert server.session.snapshot()["tick"] == 0
    assert request(
        server, "/api/step", body={"mode": "manual", "actions": []}
    )[0] == 400


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "192.168.0.2", "example.com"]
)
def test_server_refuses_non_loopback_binding(host: str) -> None:
    with pytest.raises(ObservatoryError, match="loopback"):
        create_server(session(), host=host, port=0)


def test_reset_retains_authored_edits_to_a_catalogue_id() -> None:
    run = ObservatorySession("floodplain-relief", seed=7319)
    factory = run.scenario_document()
    authored = run.scenario_document()
    authored["title"] = "A deliberately edited expedition"
    authored["cells"][0]["terrain"] = "ruins"
    run.apply_scenario(authored)
    expected = run.scenario_document()
    run.step([])
    run.reset("floodplain-relief", 7319, "pathfinder")
    assert run.authority.tick == 0
    assert run.scenario_document() == expected
    assert run.style == "pathfinder"
    run.reset("floodplain-relief", 7319, "steward", regenerate=True)
    assert run.scenario_document() == factory


def test_scripted_control_can_resume_after_manual_generation_gaps() -> None:
    run = session()
    run.step()
    run.step([])
    run.step([])
    run.step([])
    result = run.step()
    assert result["tick"] == 5
    assert run.snapshot()["controller"]["memory"] is not None


def test_commander_receipt_projection_has_no_private_digest() -> None:
    run = session()
    run.step([])
    commander = run.snapshot("commander")
    assert "state_hash" not in commander["last_step"]
    assert commander["diagnostics"]["surface"].startswith("operator-only")
    assert "authoritative_current_state_hash" in commander["diagnostics"]
    assert "state_hash" in run.snapshot("observer")["last_step"]
