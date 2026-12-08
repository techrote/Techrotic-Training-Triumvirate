"""Exercise actual local browser controls and retain screenshots/receipts."""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from playwright.sync_api import sync_playwright  # noqa: E402

from techrotic_training_triumvirate.worldlab.observatory import (  # noqa: E402
    ObservatorySession,
    create_server,
)
from techrotic_training_triumvirate.worldlab.replay import verify_replay  # noqa: E402


def run(output: Path, browser_executable: str | None = None) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    session = ObservatorySession(scenario_id="floodplain-relief", seed=24301)
    server = create_server(session, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = f"http://127.0.0.1:{server.server_address[1]}"
    errors: list[str] = []
    checks: list[str] = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=browser_executable)
            browser_version = browser.version
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(address, wait_until="networkidle")
            page.locator("#world-map").wait_for(state="visible")
            assert page.locator("#scenario-select option").count() >= 4
            assert page.locator("#style-select option").count() >= 3
            checks.append("actual canvas and scenario/style controls loaded")
            page.screenshot(path=str(output / "commander-start.png"), full_page=True)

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
            before = int(re.sub(r"\D", "", page.locator("#tick-value").inner_text()))
            page.locator("#orders-submit").click()
            page.wait_for_function(
                "(before) => Number(document.querySelector('#tick-value').textContent"
                ".replace(/[^0-9]/g,'')) > before",
                arg=before,
            )
            checks.append("manual bounded order dispatched through authority")

            page.locator("#view-observer").click()
            page.screenshot(path=str(output / "observer-world.png"), full_page=True)
            page.locator("#view-commander").click()
            page.screenshot(path=str(output / "commander-progress.png"), full_page=True)
            checks.append("separate observer and commander presentation")

            with page.expect_download() as download_info:
                page.locator("#replay-export").click()
            download = download_info.value
            replay_path = output / "browser-replay.json"
            download.save_as(str(replay_path))
            verified = verify_replay(replay_path.read_bytes()).to_dict()
            checks.append("browser-exported trace independently replays")

            page.locator("#studio-open").click()
            page.locator("#studio-dialog").wait_for(state="visible")
            page.locator("#studio-json").fill('{"schema":"invalid"}')
            page.locator("#studio-apply").click()
            page.locator("#studio-error").wait_for(state="visible")
            assert page.locator("#studio-error").inner_text().strip()
            page.screenshot(path=str(output / "authoring-refusal.png"), full_page=True)
            checks.append("malformed scenario refused in the actual studio")
            page.locator("#studio-close").click()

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
        result: dict[str, object] = {
            "passed": True,
            "checks": checks,
            "browser_version": browser_version,
            "browser_errors": errors,
            "replay_verification": verified,
            "model_executed": False,
            "admission_eligible": False,
        }
        (output / "browser-results.json").write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        return result
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser-executable")
    args = parser.parse_args()
    print(json.dumps(run(args.output, args.browser_executable), sort_keys=True))


if __name__ == "__main__":
    main()
