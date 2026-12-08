"""Local, model-free observatory and manual control of the experimental world.

Only an authority-produced commander observation reaches the scripted controller.
Observer projections, scenario documents and replay archives are human diagnostic
surfaces. They are never passed to a policy.
"""

from __future__ import annotations

import copy
import hmac
import secrets
import threading
import webbrowser
from collections.abc import Mapping, Sequence
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from ..schemas import canonical_json, content_hash
from .authority import WorldLabAuthority
from .model import Scenario
from .policies import ScriptedCommander
from .replay import (
    MANUAL_SOURCE,
    MAX_REPLAY_BYTES,
    ReplayError,
    ReplayRecorder,
    authority_at,
    bounded_json,
    verify_replay,
)
from .scenarios import make_scenario, scenario_catalog

STYLES = ("steward", "pathfinder", "quartermaster")
MAX_REQUEST_BYTES = 512 * 1024
_WEB = Path(__file__).with_name("web")
_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class ObservatoryError(ValueError):
    """An invalid laboratory operation; the active session remains available."""


def _style(style: object) -> str:
    if not isinstance(style, str) or style not in STYLES:
        raise ObservatoryError(f"style must be one of {', '.join(STYLES)}")
    return style


def _cursor(value: object, maximum: int) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ObservatoryError(f"cursor must be an integer in 0..{maximum}")
    return value


def _request_fields(value: dict[str, Any], fields: set[str]) -> None:
    if set(value) != fields:
        raise ObservatoryError(f"request must have exactly {sorted(fields)}")


def _visible_step(
    frame: dict[str, Any] | None, view: str
) -> dict[str, Any] | None:
    if frame is None:
        return None
    result = copy.deepcopy(frame["result"])
    if view == "commander":
        # Full authority events may include changes behind fog. Never send that
        # stream with a UI response labelled as the commander's view.
        observation = result["observation"]
        result["events"] = copy.deepcopy(observation.get("events", []))
        result["results"] = copy.deepcopy(observation.get("feedback", []))
        result.pop("state_hash", None)
    return cast(dict[str, Any], result)


class ObservatorySession:
    """A locked authority, recording and controller with explicit replay mode."""

    def __init__(
        self,
        scenario_id: str | None = None,
        seed: int = 24301,
        style: str = "steward",
        *,
        source_revision: str = "working-tree",
        scenario: Scenario | dict[str, Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.source_revision = source_revision
        self.style = _style(style)
        if scenario is not None:
            spec = (
                scenario
                if isinstance(scenario, Scenario)
                else Scenario.from_dict(scenario)
            )
        else:
            if scenario_id is None:
                scenario_id = str(scenario_catalog()[0]["id"])
            spec = make_scenario(scenario_id, seed=seed)
        self._install(
            ReplayRecorder(spec, source_revision=source_revision), replay=False
        )

    def _install(self, recorder: ReplayRecorder, *, replay: bool) -> None:
        self.recorder = recorder
        self.controller = ScriptedCommander(style=self.style)
        self._replay_mode = replay
        self._cursor = recorder.step_count
        self._view_authority = recorder.authority
        self._verification: dict[str, Any] | None = None

    @property
    def authority(self) -> WorldLabAuthority:
        """Current authority, never supplied to a controller."""
        return self.recorder.authority

    @property
    def replay_mode(self) -> bool:
        return self._replay_mode

    def reset(
        self,
        scenario_id: str | None = None,
        seed: int | None = None,
        style: str | None = None,
        *,
        regenerate: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            new_style = _style(style if style is not None else self.style)
            if type(regenerate) is not bool:
                raise ObservatoryError("regenerate must be a boolean")
            current = self.recorder.scenario
            selected_id = current.id if scenario_id is None else scenario_id
            selected_seed = current.seed if seed is None else seed
            if (
                not regenerate
                and selected_id == current.id
                and selected_seed == current.seed
            ):
                # Reset the actual authored document, including edits to a
                # catalogue scenario. Reloading a preset is a distinct action.
                spec = Scenario.from_dict(current.to_dict())
            else:
                spec = make_scenario(selected_id, seed=selected_seed)
            recorder = ReplayRecorder(spec, source_revision=self.source_revision)
            self.style = new_style
            self._install(recorder, replay=False)
            return self.snapshot()

    def apply_scenario(
        self, value: object, *, style: str | None = None
    ) -> dict[str, Any]:
        """Validate an authored document before replacing the active session."""
        with self._lock:
            raw = bounded_json(value, max_bytes=MAX_REQUEST_BYTES)
            spec = Scenario.from_dict(raw)
            new_style = _style(style if style is not None else self.style)
            recorder = ReplayRecorder(spec, source_revision=self.source_revision)
            self.style = new_style
            self._install(recorder, replay=False)
            return self.snapshot()

    def scenario_document(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.recorder.scenario.to_dict())

    def step(
        self, actions: Sequence[Mapping[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Advance one tick: None invokes script, [] is an explicit manual wait."""
        with self._lock:
            if self._replay_mode:
                raise ObservatoryError(
                    "loaded replay is read-only; reset to run a new world"
                )
            observation = self.recorder.authority.commander_observation()
            if actions is None:
                # The controller gets no authority, blueprint, observer state,
                # replay events, future perturbation, or evaluation annotations.
                controller = copy.deepcopy(self.controller)
                decision = controller.decide(copy.deepcopy(observation))
                result = self.recorder.step(
                    decision.actions,
                    source=decision.source,
                    communications=decision.communications,
                )
                self.controller = controller
            else:
                result = self.recorder.step(actions, source=MANUAL_SOURCE)
            self._cursor = self.recorder.step_count
            self._view_authority = self.recorder.authority
            return result

    def export_replay(self) -> dict[str, Any]:
        with self._lock:
            return self.recorder.export()

    def load_replay(self, value: object) -> dict[str, Any]:
        """Read back every transition before publishing a read-only replay."""
        verified = verify_replay(value)
        with self._lock:
            self._install(verified.recorder, replay=True)
            self._verification = verified.to_dict()
            return self.snapshot()

    def seek(self, cursor: int) -> dict[str, Any]:
        with self._lock:
            if not self._replay_mode:
                raise ObservatoryError(
                    "seek is available after loading a verified replay"
                )
            selected = _cursor(cursor, self.recorder.step_count)
            candidate = authority_at(self.recorder, selected)
            self._cursor = selected
            self._view_authority = candidate
            return self.snapshot()

    def snapshot(self, view: str = "commander") -> dict[str, Any]:
        """Return the chosen human view, with admitted diagnostics kept separate."""
        with self._lock:
            if view not in ("commander", "observer"):
                raise ObservatoryError("view must be commander or observer")
            authority = self._view_authority
            observation = authority.commander_observation()
            observed_cells = observation["cells"]
            assert isinstance(observed_cells, list)
            world = (
                authority.private_snapshot() if view == "observer" else observation
            )
            scenario = self.recorder.scenario
            history = self.recorder.history_summary(
                self._cursor, observer=view == "observer"
            )
            last = history["last_frame"]
            result: dict[str, Any] = {
                "schema": "ttt.worldlab.observatory",
                "version": 1,
                "tick": observation["tick"],
                "generation": observation["generation"],
                "done": False if last is None else bool(last["result"]["done"]),
                "success": False if last is None else bool(last["result"]["success"]),
                "view": view,
                "view_description": (
                    "Privileged observer; hidden state never enters the controller."
                    if view == "observer"
                    else "Map/events are admitted facts; run metadata is operator-only."
                ),
                "scenario": {
                    "id": scenario.id,
                    "title": scenario.title,
                    "description": scenario.description,
                    "seed": scenario.seed,
                    "max_ticks": scenario.max_ticks,
                    "hash": scenario.content_hash(),
                },
                "world": world,
                "commander_observation": observation,
                "controller": {
                    "identity": copy.deepcopy(self.controller.identity),
                    "style": self.style,
                    "memory": (
                        None if self._replay_mode else self.controller.memory.to_dict()
                    ),
                    "memory_note": (
                        "Replay restores authority; memory is not regenerated."
                        if self._replay_mode
                        else "Memory derives only from admitted observations."
                    ),
                    "model_execution": False,
                },
                "replay": {
                    "mode": self._replay_mode,
                    "cursor": self._cursor,
                    "length": self.recorder.step_count,
                    "verification": self._verification,
                    "origin": (
                        "Imported attribution is untrusted; transitions verified."
                        if self._replay_mode
                        else "Locally recorded model-free experiment."
                    ),
                },
                "last_step": _visible_step(last, view),
                "last_decision": (
                    None if last is None else copy.deepcopy(last["submission"])
                ),
                "recent_events": history["events"],
                "communications": history["communications"],
                "diagnostics": {
                    "surface": "operator-only; never commander input",
                    "accepted": history["accepted"],
                    "rejected": history["rejected"],
                    "steps": self._cursor,
                    "observed_cells": len(observed_cells),
                    "map_cells": scenario.width * scenario.height,
                    "observation_hash": content_hash(observation),
                    "authoritative_current_state_hash": authority.state_hash(),
                    "source_revision": self.recorder.source_revision,
                    "admission_evidence": False,
                },
                "timeline": history["timeline"],
            }
            return copy.deepcopy(result)


class ObservatoryServer(ThreadingHTTPServer):
    """Loopback-only same-origin server with bounded mutation requests."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self, session: ObservatorySession, *, host: str = "127.0.0.1", port: int = 8765
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ObservatoryError("observatory may bind only to IPv4 loopback")
        if type(port) is not int or not 0 <= port <= 65535:
            raise ObservatoryError("port must be an integer in 0..65535")
        self.session = session
        self.csrf_token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), _Handler)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: ObservatoryServer
    server_version = "TTTWorldLab/1"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        # No request contents or browser URLs are printed to logs.
        return

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(5.0)

    def _host_allowed(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        port = self.server.server_address[1]
        return len(hosts) == 1 and hosts[0] in {
            f"127.0.0.1:{port}",
            f"localhost:{port}",
        }

    def _response(
        self,
        payload: bytes,
        *,
        status: int = HTTPStatus.OK,
        content_type: str = "application/json; charset=utf-8",
        attachment: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        if attachment:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{attachment}"'
            )
        self.end_headers()
        with suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(payload)

    def _json(self, value: object, *, status: int = HTTPStatus.OK) -> None:
        self._response(canonical_json(value).encode("utf-8"), status=status)

    def _error(self, message: str, *, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._json({"error": message}, status=status)

    def _path(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc or parsed.fragment:
            raise ObservatoryError("only local absolute paths are supported")
        query = parse_qs(parsed.query, strict_parsing=True, max_num_fields=4)
        return parsed.path, query

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._error("unrecognized loopback Host", status=HTTPStatus.FORBIDDEN)
            return
        try:
            path, query = self._path()
            if path in _ASSETS and not query:
                filename, mime = _ASSETS[path]
                self._response((_WEB / filename).read_bytes(), content_type=mime)
            elif path == "/api/state":
                if set(query) - {"view"} or len(query.get("view", [])) > 1:
                    raise ObservatoryError("unsupported state query")
                view = query.get("view", ["commander"])[0]
                state = self.server.session.snapshot(view)
                state["csrf_token"] = self.server.csrf_token
                self._json(state)
            elif path == "/api/catalog" and not query:
                self._json({"scenarios": scenario_catalog(), "styles": list(STYLES)})
            elif path == "/api/scenario" and not query:
                self._response(
                    canonical_json(
                        self.server.session.scenario_document()
                    ).encode("utf-8"),
                    attachment="worldlab-scenario.json",
                )
            elif path == "/api/replay" and not query:
                self._response(
                    canonical_json(self.server.session.export_replay()).encode("utf-8"),
                    attachment="worldlab-replay.json",
                )
            elif path == "/favicon.ico" and not query:
                self._response(b"", status=HTTPStatus.NO_CONTENT)
            else:
                self._error("unknown observatory route", status=HTTPStatus.NOT_FOUND)
        except (ValueError, TypeError) as exc:
            self._error(str(exc))
        except OSError:
            self._error(
                "local observatory assets unavailable",
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def _body(self, maximum: int) -> dict[str, Any]:
        if self.headers.get("Transfer-Encoding") is not None:
            raise ObservatoryError("chunked or encoded request bodies are unsupported")
        lengths = self.headers.get_all("Content-Length") or []
        if (
            len(lengths) != 1
            or not lengths[0].isascii()
            or not lengths[0].isdecimal()
        ):
            raise ObservatoryError("exactly one numeric Content-Length is required")
        length = int(lengths[0])
        if not 1 <= length <= maximum:
            raise ReplayError(f"request body must contain 1..{maximum} bytes")
        if self.headers.get_content_type() != "application/json":
            raise ObservatoryError("request Content-Type must be application/json")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ObservatoryError("incomplete request body")
        return bounded_json(body, max_bytes=maximum)

    def do_POST(self) -> None:
        if not self._host_allowed():
            self._error("unrecognized loopback Host", status=HTTPStatus.FORBIDDEN)
            return
        port = self.server.server_address[1]
        origins = self.headers.get_all("Origin") or []
        if len(origins) > 1 or (
            origins
            and origins[0] not in {
                f"http://127.0.0.1:{port}",
                f"http://localhost:{port}",
            }
        ):
            self._error("cross-origin mutations refused", status=HTTPStatus.FORBIDDEN)
            return
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            self._error("cross-site mutations refused", status=HTTPStatus.FORBIDDEN)
            return
        tokens = self.headers.get_all("X-Worldlab-Token") or []
        if (
            len(tokens) != 1
            or not tokens[0].isascii()
            or not hmac.compare_digest(tokens[0], self.server.csrf_token)
        ):
            self._error(
                "missing or invalid session token", status=HTTPStatus.FORBIDDEN
            )
            return
        try:
            path, query = self._path()
            if query:
                raise ObservatoryError("mutation routes do not accept query parameters")
            maximum = (
                MAX_REPLAY_BYTES + 64
                if path == "/api/replay/import"
                else MAX_REQUEST_BYTES
            )
            body = self._body(maximum)
            session = self.server.session
            if path == "/api/step":
                _request_fields(body, {"mode", "actions"})
                if body["mode"] not in ("scripted", "manual"):
                    raise ObservatoryError("step.mode must be scripted or manual")
                if not isinstance(body["actions"], list):
                    raise ObservatoryError("step.actions must be an array")
                if body["mode"] == "scripted" and body["actions"]:
                    raise ObservatoryError(
                        "scripted steps cannot contain manual actions"
                    )
                session.step(None if body["mode"] == "scripted" else body["actions"])
            elif path == "/api/reset":
                fields = {"scenario_id", "seed", "style"}
                if "regenerate" in body:
                    fields.add("regenerate")
                _request_fields(body, fields)
                if not isinstance(body["scenario_id"], str):
                    raise ObservatoryError("scenario_id must be a string")
                if type(body["seed"]) is not int:
                    raise ObservatoryError("seed must be an integer")
                session.reset(
                    body["scenario_id"],
                    body["seed"],
                    _style(body["style"]),
                    regenerate=body.get("regenerate", False),
                )
            elif path == "/api/scenario/validate":
                _request_fields(body, {"scenario"})
                checked = Scenario.from_dict(
                    bounded_json(body["scenario"], max_bytes=MAX_REQUEST_BYTES)
                )
                self._json({"ok": True, "scenario": checked.to_dict()})
                return
            elif path == "/api/scenario/apply":
                _request_fields(body, {"scenario", "style"})
                session.apply_scenario(
                    body["scenario"], style=_style(body["style"])
                )
            elif path == "/api/replay/import":
                # Direct archive bodies preserve duplicate-key detection even
                # for large files. The small in-process wrapper is also accepted.
                if set(body) == {"replay"}:
                    session.load_replay(body["replay"])
                else:
                    session.load_replay(body)
            elif path == "/api/replay/seek":
                _request_fields(body, {"cursor"})
                session.seek(_cursor(body["cursor"], session.recorder.step_count))
            else:
                self._error("unknown observatory route", status=HTTPStatus.NOT_FOUND)
                return
            self._json({"ok": True})
        except (ValueError, TypeError) as exc:
            self._error(str(exc))
        except TimeoutError:
            self._error("request body timed out", status=HTTPStatus.REQUEST_TIMEOUT)


def create_server(
    session: ObservatorySession | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ObservatoryServer:
    """Construct a server; port=0 supports isolated tests and local sessions."""
    return ObservatoryServer(session or ObservatorySession(), host=host, port=port)


def serve(
    session: ObservatorySession | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
) -> None:
    """Serve until interrupted; never launch training, inference, or GPU work."""
    with create_server(session, host=host, port=port) as server:
        print(f"Commander World Observatory: {server.url}", flush=True)
        print("Model-free experimental control. Press Ctrl+C to stop.", flush=True)
        if open_browser:
            webbrowser.open(server.url)
        with suppress(KeyboardInterrupt):
            server.serve_forever(poll_interval=0.25)
