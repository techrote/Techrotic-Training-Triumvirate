"""Exercise actual local browser controls and retain screenshots/receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import threading
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

from techrotic_training_triumvirate.worldlab.observatory import (  # noqa: E402
    ObservatorySession,
    create_server,
)
from techrotic_training_triumvirate.worldlab.provenance import (  # noqa: E402
    runtime_source_identity,
)
from techrotic_training_triumvirate.worldlab.replay import verify_replay  # noqa: E402


def _tick(page: Page) -> int:
    return int(re.sub(r"\D", "", page.locator("#tick-value").inner_text()))


def _wait_tick(page: Page, tick: int) -> None:
    page.wait_for_function(
        "(tick) => Number(document.querySelector('#tick-value').textContent"
        ".replace(/[^0-9]/g,'')) === tick",
        arg=tick,
    )


def _render_boundary(page: Page) -> None:
    """Yield to a real paint opportunity, without an arbitrary timing sleep."""
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")


def _view_race(
    page: Page, session: ObservatorySession, *, inject_error: bool
) -> dict[str, object]:
    """Hold an actual observer response until a newer commander request wins.

    The first fixture releases the real privileged response. The second injects
    a labelled late HTTP error after fetching that same real response. Neither
    fixture advances simulation time or substitutes a fake commander projection.
    """
    page.locator('#view-commander[aria-pressed="true"]').wait_for()
    before_tick = session.authority.tick
    before_canvas = page.locator("#world-map").evaluate("canvas => canvas.toDataURL()")
    commander_cells = len(session.snapshot()["commander_observation"]["cells"])
    page.evaluate(
        """(injectError) => {
          const originalFetch = window.fetch.bind(window);
          const probe = {
            originalFetch, injectError, observerStarted: false,
            observerArrived: false, observerConsumed: false,
            commanderConsumed: false, release: null, observerCells: 0
          };
          window.__tttWorldlabViewProbe = probe;
          window.fetch = async (input, options) => {
            const url = typeof input === 'string' ? input : input.url;
            if (url.includes('/api/state?view=observer') && !probe.observerStarted) {
              probe.observerStarted = true;
              const actual = await originalFetch(input, options);
              const body = await actual.clone().json();
              if (body.view !== 'observer') {
                throw new Error('probe received wrong view');
              }
              probe.observerCells = body.world.cells.length;
              probe.observerArrived = true;
              await new Promise(resolve => { probe.release = resolve; });
              const response = injectError
                ? new Response(JSON.stringify({error: 'injected stale observer error'}),
                    {status: 503, headers: {'Content-Type': 'application/json'}})
                : actual;
              const read = response.json.bind(response);
              response.json = async () => {
                const value = await read();
                probe.observerConsumed = true;
                return value;
              };
              return response;
            }
            const response = await originalFetch(input, options);
            if (url.includes('/api/state?view=commander')) {
              const read = response.json.bind(response);
              response.json = async () => {
                const value = await read();
                probe.commanderConsumed = true;
                return value;
              };
            }
            return response;
          };
        }""",
        inject_error,
    )
    try:
        page.locator("#view-observer").click()
        page.wait_for_function("() => window.__tttWorldlabViewProbe.observerArrived")
        # The observer response is now completely received but withheld from
        # application code. The next click really creates the opposite request.
        page.locator("#view-commander").click()
        page.wait_for_function("() => window.__tttWorldlabViewProbe.commanderConsumed")
        _render_boundary(page)
        page.locator('#view-commander[aria-pressed="true"]').wait_for()
        page.evaluate("() => window.__tttWorldlabViewProbe.release()")
        page.wait_for_function("() => window.__tttWorldlabViewProbe.observerConsumed")
        _render_boundary(page)
        after_canvas = page.locator("#world-map").evaluate(
            "canvas => canvas.toDataURL()"
        )
        observer_cells = page.evaluate(
            "() => window.__tttWorldlabViewProbe.observerCells"
        )
        assert observer_cells > commander_cells, "fixture must include hidden terrain"
        assert page.locator("#view-commander").get_attribute("aria-pressed") == "true"
        assert "observer" not in (
            page.locator("#view-notice").get_attribute("class") or ""
        )
        assert not page.locator("#error-notice").is_visible()
        assert before_canvas == after_canvas, "stale response changed commander canvas"
        assert _tick(page) == before_tick == session.authority.tick
        return {
            "injected_status": 503 if inject_error else None,
            "commander_cells": commander_cells,
            "withheld_observer_cells": observer_cells,
            "canvas_sha256_before": hashlib.sha256(before_canvas.encode()).hexdigest(),
            "canvas_sha256_after": hashlib.sha256(after_canvas.encode()).hexdigest(),
            "world_tick": before_tick,
            "passed": True,
        }
    finally:
        page.evaluate(
            """() => {
              const probe = window.__tttWorldlabViewProbe;
              if (probe) {
                if (probe.release) probe.release();
                window.fetch = probe.originalFetch;
                delete window.__tttWorldlabViewProbe;
              }
            }"""
        )


def _open_studio_json(page: Page) -> None:
    page.locator("#studio-open").click()
    page.locator("#studio-dialog").wait_for(state="visible")
    if not page.locator("#studio-json").is_visible():
        page.locator("details.raw-editor > summary").click()
    page.locator("#studio-json").wait_for(state="visible")


def _canvas_resize_regression(page: Page, output: Path) -> dict[str, object]:
    """Exercise real canvas layout below its gutters, hidden, and after reopening."""
    original_viewport = page.viewport_size
    before_tick = _tick(page)
    page.locator("#studio-open").click()
    page.locator("#studio-dialog").wait_for(state="visible")
    page.locator('#studio-map[data-ready="true"]').wait_for()
    try:
        layouts = page.evaluate(
            """async () => {
              const canvases = ['world-map', 'studio-map'].map(id =>
                document.getElementById(id));
              const styles = canvases.map(canvas => canvas.getAttribute('style'));
              const measure = () => canvases.map(canvas => {
                const rect = canvas.getBoundingClientRect();
                return {id: canvas.id, width: rect.width, height: rect.height,
                  ready: canvas.dataset.ready};
              });
              const repaint = async () => {
                window.dispatchEvent(new Event('resize'));
                await new Promise(resolve => requestAnimationFrame(resolve));
              };
              try {
                for (const canvas of canvases) {
                  canvas.style.width = '32px';
                  canvas.style.height = '32px';
                }
                await repaint();
                const tiny = measure();
                for (const canvas of canvases) canvas.style.display = 'none';
                await repaint();
                return {tiny, hidden: measure()};
              } finally {
                canvases.forEach((canvas, index) => {
                  if (styles[index] === null) canvas.removeAttribute('style');
                  else canvas.setAttribute('style', styles[index]);
                });
                await repaint();
              }
            }"""
        )
        for canvas in layouts["tiny"]:
            assert 0 < canvas["width"] <= 32 and 0 < canvas["height"] <= 32
            assert canvas["ready"] == "false", "tiny canvas must defer map drawing"
        for canvas in layouts["hidden"]:
            assert canvas["width"] == canvas["height"] == 0
            assert canvas["ready"] == "false", "hidden canvas must defer map drawing"
        page.locator('#studio-map[data-ready="true"]').wait_for()
        page.locator("#studio-close").click()
        page.locator("#studio-dialog").wait_for(state="hidden")
        page.set_viewport_size({"width": 900, "height": 780})
        _render_boundary(page)
        page.locator("#studio-open").click()
        page.locator("#studio-dialog").wait_for(state="visible")
        page.locator('#studio-map[data-ready="true"]').wait_for()
        page.wait_for_function(
            """() => {
              const canvas = document.getElementById('studio-map');
              const rect = canvas.getBoundingClientRect();
              const ratio = Math.min(2, window.devicePixelRatio || 1);
              return rect.width > 46 && rect.height > 44 &&
                canvas.width === Math.round(rect.width * ratio) &&
                canvas.height === Math.round(rect.height * ratio);
            }"""
        )
        page.screenshot(
            path=str(output / "studio-reopened-resized.png"), full_page=True
        )
        assert _tick(page) == before_tick
        return {
            "layouts": layouts,
            "reopened_viewport": page.viewport_size,
            "passed": True,
        }
    finally:
        if page.locator("#studio-dialog").is_visible():
            page.locator("#studio-close").click()
        if original_viewport is not None:
            page.set_viewport_size(original_viewport)
        _render_boundary(page)


def run(
    output: Path,
    browser_executable: str | None = None,
    *,
    code_revision: str = "working-tree",
) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    source_before = runtime_source_identity(code_revision)
    driver_before = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    session = ObservatorySession(
        scenario_id="floodplain-relief", seed=24301, source_revision=code_revision
    )
    server = create_server(session, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = f"http://127.0.0.1:{server.server_address[1]}"
    errors: list[str] = []
    checks: list[str] = []
    race_results: list[dict[str, object]] = []
    browser_version = "unavailable"
    stage = "browser startup"
    result: dict[str, object] = {
        "passed": False,
        "checks": checks,
        "browser_errors": errors,
        "view_races": race_results,
        "source": source_before,
        "browser_driver_sha256": driver_before,
        "source_unchanged": None,
        "model_executed": False,
        "admission_eligible": False,
    }
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=browser_executable)
            browser_version = browser.version
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(address, wait_until="networkidle")
            page.locator("#world-map").wait_for(state="visible")
            page.locator('#world-map[data-ready="true"]').wait_for()
            assert page.locator("#scenario-select option").count() >= 4
            assert page.locator("#style-select option").count() >= 3
            assert "tick null" not in page.locator("#objectives-list").inner_text()
            checks.append("actual canvas and scenario/style controls loaded")
            page.screenshot(path=str(output / "commander-start.png"), full_page=True)

            stage = "scripted and manual controls"
            page.locator("#scenario-select").select_option("floodplain-relief")
            page.locator("#style-select").select_option("steward")
            page.locator("#seed-input").fill("24301")
            page.locator("#reset-button").click()
            page.wait_for_function(
                "() => Number(document.querySelector('#tick-value').textContent"
                ".replace(/[^0-9]/g,'')) === 0"
            )
            page.locator("#step-button").click()
            page.wait_for_function(
                "() => Number(document.querySelector('#tick-value').textContent"
                ".replace(/[^0-9]/g,'')) >= 1"
            )
            checks.append("reset and scripted step changed actual authority tick")
            page.locator("#play-button").click()
            page.wait_for_function(
                "() => Number(document.querySelector('#tick-value').textContent"
                ".replace(/[^0-9]/g,'')) >= 4"
            )
            page.locator("#play-button").click()
            checks.append("continuous play and pause")

            page.locator("#order-op").select_option("wait")
            page.locator("#queue-button").click()
            before = _tick(page)
            page.locator("#orders-submit").click()
            page.wait_for_function(
                "(before) => Number(document.querySelector('#tick-value').textContent"
                ".replace(/[^0-9]/g,'')) > before",
                arg=before,
            )
            checks.append("manual bounded order dispatched through authority")

            page.locator("#view-observer").click()
            page.locator('#view-observer[aria-pressed="true"]').wait_for()
            page.locator("#view-notice.observer").wait_for()
            page.screenshot(path=str(output / "observer-world.png"), full_page=True)
            page.locator("#view-commander").click()
            page.locator('#view-commander[aria-pressed="true"]').wait_for()
            page.screenshot(path=str(output / "commander-progress.png"), full_page=True)
            checks.append("separate observer and commander presentation")

            stage = "delayed information-surface responses"
            race_results.append(_view_race(page, session, inject_error=False))
            race_results.append(_view_race(page, session, inject_error=True))
            page.screenshot(
                path=str(output / "commander-after-view-races.png"), full_page=True
            )
            checks.append(
                "late observer response and error cannot replace commander projection"
            )

            stage = "replay export and independent verification"
            with page.expect_download() as download_info:
                page.locator("#replay-export").click()
            download = download_info.value
            replay_path = output / "browser-replay.json"
            download.save_as(str(replay_path))
            verified = verify_replay(replay_path.read_bytes()).to_dict()
            result["replay_verification"] = verified
            checks.append("browser-exported trace independently replays")

            stage = "canvas layout and studio reopening"
            result["canvas_resize"] = _canvas_resize_regression(page, output)
            assert not errors, errors
            checks.append(
                "tiny and hidden canvases recover after studio resize and reopening"
            )

            stage = "invalid scenario refusal"
            _open_studio_json(page)
            page.locator("#studio-json").fill('{"schema":"invalid"}')
            page.locator("#studio-apply").click()
            page.locator("#studio-error").wait_for(state="visible")
            assert page.locator("#studio-error").inner_text().strip()
            page.screenshot(path=str(output / "authoring-refusal.png"), full_page=True)
            checks.append("malformed scenario refused in the actual studio")
            page.locator("#studio-close").click()

            stage = "valid authoring, long identity and document-preserving reset"
            _open_studio_json(page)
            factory = json.loads(page.locator("#studio-json").input_value())
            authored = json.loads(json.dumps(factory))
            authored["title"] = "Browser-authored crossing"
            authored["cells"][0]["terrain"] = "ruins"
            long_unit_id = "browser-unit-" + "x" * 51
            assert len(long_unit_id) == 64
            authored["units"][0]["id"] = long_unit_id
            page.locator("#studio-json").fill(json.dumps(authored))
            page.locator("#studio-apply").click()
            page.locator("#studio-dialog").wait_for(state="hidden")
            page.wait_for_function(
                "() => document.querySelector('#scenario-title').textContent"
                " === 'Browser-authored crossing'"
            )
            _wait_tick(page, 0)
            admitted_authored = session.scenario_document()
            assert admitted_authored["cells"][0]["terrain"] == "ruins"
            assert any(
                unit["id"] == long_unit_id for unit in admitted_authored["units"]
            )
            page.locator("#order-unit").select_option(long_unit_id)
            page.locator("#order-op").select_option("wait")
            page.locator("#queue-button").click()
            page.locator("#orders-submit").click()
            _wait_tick(page, 1)
            manual_frame = session.recorder.steps[-1]
            manual_action = manual_frame["submission"]["actions"][0]
            assert manual_action["unit_id"] == long_unit_id
            assert len(manual_action["id"]) <= 64
            assert manual_frame["result"]["results"][0]["accepted"] is True
            checks.append("manual UI handles a maximum-length unit identity")

            page.locator("#reset-button").click()
            _wait_tick(page, 0)
            assert session.scenario_document() == admitted_authored
            assert page.locator("#scenario-title").inner_text() == authored["title"]
            page.screenshot(path=str(output / "authored-reset.png"), full_page=True)
            (output / "browser-authored-scenario.json").write_text(
                json.dumps(admitted_authored, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )
            page.locator("#preset-reload").click()
            page.wait_for_function(
                "(title) => document.querySelector('#scenario-title').textContent"
                " === title",
                arg=factory["title"],
            )
            assert session.scenario_document() == factory
            checks.append(
                "valid authored world survives reset; explicit reload restores preset"
            )

            stage = "interactive replay import, seeking and read-only controls"
            with page.expect_file_chooser() as chooser_info:
                page.locator("#replay-import").click()
            chooser_info.value.set_files(str(replay_path))
            page.wait_for_function(
                "() => document.querySelector('#replay-label').textContent"
                " === 'VERIFIED / READ-ONLY' &&"
                " document.querySelector('#replay-cursor').value === '0'"
            )
            _wait_tick(page, 0)
            assert session.replay_mode
            assert page.locator("#queue-button").is_disabled()
            assert page.locator("#orders-submit").is_disabled()
            assert page.locator("#wait-button").is_disabled()
            page.screenshot(
                path=str(output / "verified-replay-start.png"), full_page=True
            )
            page.locator("#step-button").click()
            _wait_tick(page, 1)
            page.locator("#replay-cursor").focus()
            page.locator("#replay-cursor").press("End")
            final_tick = json.loads(replay_path.read_text())["steps"][-1]["result"][
                "tick"
            ]
            _wait_tick(page, final_tick)
            page.wait_for_function(
                "() => document.querySelector('#step-button').disabled"
            )
            assert session.snapshot()["replay"]["cursor"] == verified["steps"]
            page.screenshot(
                path=str(output / "verified-replay-final.png"), full_page=True
            )
            checks.append(
                "replay file imported, independently verified and sought by UI"
            )
            checks.append("loaded replay disables manual authority controls")

            stage = "other public scenarios"
            for scenario_id in ("island-expedition", "winter-relay", "ashfall-salvage"):
                page.locator("#scenario-select").select_option(scenario_id)
                page.locator("#reset-button").click()
                page.wait_for_function(
                    "() => Number(document.querySelector('#tick-value').textContent"
                    ".replace(/[^0-9]/g,'')) === 0"
                )
                page.locator("#step-button").click()
                page.wait_for_function(
                    "() => Number(document.querySelector('#tick-value').textContent"
                    ".replace(/[^0-9]/g,'')) === 1"
                )
                checks.append(f"{scenario_id} reset and stepped in browser")

            assert not errors, errors
            browser.close()
        if runtime_source_identity(code_revision) != source_before:
            raise RuntimeError(
                "executing application source changed during browser run"
            )
        if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != driver_before:
            raise RuntimeError("browser qualification driver changed during run")
        result["passed"] = True
        result["browser_version"] = browser_version
        result["source_unchanged"] = True
        (output / "browser-results.json").write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        return result
    except Exception as exc:
        result["browser_version"] = browser_version
        result["failure"] = {
            "stage": stage,
            "type": type(exc).__name__,
            "message": str(exc),
        }
        (output / "browser-results.json").write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        with suppress(Exception):
            page.screenshot(
                path=str(output / "failure.png"), full_page=True, timeout=5000
            )
        raise
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser-executable")
    parser.add_argument("--code-revision", default="working-tree")
    args = parser.parse_args()
    print(
        json.dumps(
            run(
                args.output,
                args.browser_executable,
                code_revision=args.code_revision,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
