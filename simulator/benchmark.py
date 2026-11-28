from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import statistics
import threading
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from mss import MSS
from playwright.sync_api import sync_playwright

from kaauto.clicks import foreground
from kaauto.domain import Layout, Rect, Result, Settings, normalized
from kaauto.pipeline import Monitor
from kaauto.solver import DEMO_MODEL
from kaauto.vision import monitors

from .__main__ import QuizServer


def wait_until(check, pump, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if result := check():
            return result
        pump(25)
    raise AssertionError("A condição esperada não ocorreu dentro do prazo.")


def check_result(result: Result, question: dict, *, clicked: bool, source: str = "API"):
    actual = [normalized(result.question.prompt), *map(normalized, result.question.options)]
    expected = [normalized(question["prompt"]), *map(normalized, question["options"])]
    assert actual == expected, {"ocr": actual, "esperado": expected}
    assert result.answer and result.answer.source == source, result
    assert result.answer.index is not None, result
    assert result.question.options[result.answer.index] == question["correct"], result
    assert result.clicked is clicked, result


def main():
    parser = argparse.ArgumentParser(description="Validação de tela e cliques no simulador.")
    parser.add_argument("--browser", help="Executável do Chromium, se não for o do Playwright.")
    parser.add_argument("--models-dir", type=Path, help="Diretório existente de modelos RapidOCR.")
    parser.add_argument("--output", type=Path, default=Path("benchmark-results.json"))
    args = parser.parse_args()
    chromium = args.browser or shutil.which("chromium")
    with TemporaryDirectory(prefix="kaauto-benchmark-") as directory, QuizServer(0) as server:
        data = Path(directory)
        if args.models_dir:
            shutil.copytree(args.models_dir, data / "models")
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            metrics = run(server, data, chromium)
        finally:
            server.shutdown()
            server_thread.join()
    args.output.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(metrics["summary"], indent=2, ensure_ascii=False))


def run(server: QuizServer, data: Path, chromium: str | None) -> dict:
    with MSS() as capture:
        screens = monitors(capture)
        primary = capture.primary_monitor
        assert len(screens) == 1 and primary, "Use uma única tela no teste automatizado."
        screen = screens[0]
    origin = f"http://127.0.0.1:{server.server_port}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=chromium,
            headless=False,
            args=[
                "--start-fullscreen",
                "--force-device-scale-factor=1",
                "--disable-gpu",
                f"--window-size={screen.width},{screen.height}",
            ],
            ignore_default_args=["--enable-automation"],
        )
        try:
            page = browser.new_context(no_viewport=True).new_page()
            page.goto(origin)
            page.bring_to_front()
            cdp = page.context.new_cdp_session(page)
            window_id = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send(
                "Browser.setWindowBounds",
                {
                    "windowId": window_id,
                    "bounds": {"windowState": "fullscreen"},
                },
            )
            page.wait_for_function("window.sim")
            page.wait_for_function(
                "size => innerWidth === size[0] && innerHeight === size[1]",
                arg=[screen.width, screen.height],
                timeout=7000,
            )
            boxes = [
                page.locator(selector).bounding_box()
                for selector in ["#prompt", *[f".option:nth-child({n})" for n in range(1, 5)]]
            ]
            rects = [
                Rect(
                    round(box["x"] + 5),
                    round(box["y"] + 5),
                    round(box["width"] - 10),
                    round(box["height"] - 10),
                )
                for box in boxes
            ]
            layout = Layout(rects[0], tuple(rects[1:]), screen)
            page.evaluate("sim.blank()")
            return exercise(page, server, data, layout, origin)
        finally:
            browser.close()


def exercise(page, server: QuizServer, data: Path, layout: Layout, origin: str) -> dict:
    inbox: deque[Result] = deque()
    reports: list[dict] = []
    faults: list[Exception] = []
    statuses: deque[str] = deque(maxlen=8)
    readings = deque(maxlen=4)
    stop, auto, ready = threading.Event(), threading.Event(), threading.Event()
    settings = Settings(f"{origin}/v1", DEMO_MODEL, "")
    target_window = foreground()
    assert target_window, "O Chromium precisa estar em foco."

    def status(text):
        statuses.append(text)
        if text.startswith("Monitorando"):
            ready.set()

    def worker():
        try:
            monitor = Monitor(
                layout,
                settings,
                data,
                stop,
                auto,
                target_window,
                readings.append,
                inbox.append,
                status,
            )
            asyncio.run(monitor.run())
        except Exception as exc:  # noqa: BLE001 - propagate worker errors to test
            faults.append(exc)

    auto.set()
    thread = threading.Thread(target=worker, daemon=True)
    started = time.perf_counter()
    thread.start()
    pump = page.wait_for_timeout

    def received():
        if faults:
            raise faults[0]
        return inbox.popleft() if inbox else None

    def lookup_request(identifier):
        with server.lock:
            return any(item["id"] == identifier for item in server.requests)

    def try_question(identifier, *, clicked=True, source="API"):
        before = page.evaluate("sim.clicks.length")
        fixture = page.evaluate("id => sim.show(id)", identifier)
        try:
            result = wait_until(received, pump)
            check_result(result, fixture, clicked=clicked, source=source)
        except AssertionError:
            print(
                "Falha em",
                identifier,
                "status:",
                list(statuses),
                "OCR:",
                list(readings),
                "HTTP:",
                server.requests,
            )
            raise
        event = None
        if clicked:
            event = wait_until(lambda: page.evaluate("n => sim.clicks[n]", before), pump)
            assert event["id"] == identifier and event["correct"], event
        pump(125)
        assert page.evaluate("sim.clicks.length") == before + int(clicked)
        reports.append(
            {
                "id": identifier,
                "click_ms": event["ms"] if event else None,
                "steps": asdict(result.timing),
                "source": source,
                "status": result.status,
            }
        )
        return result

    try:
        wait_until(lambda: ready.is_set() or (faults and received()), pump, timeout=90)
        startup = (time.perf_counter() - started) * 1000
        for identifier in (
            "capital",
            "matematica",
            "matematica2",
            "quimica",
            "oceano",
            "astronomia",
            "ingles",
        ):
            try_question(identifier)
            if identifier == "capital":
                pump(750)
                assert page.evaluate("sim.clicks.length") == 1
                assert len(server.requests) == 1
        before = len(server.requests)
        try_question("duplicada", source="Cache")
        assert len(server.requests) == before
        result = try_question("baixa", clicked=False)
        assert "abaixo" in result.status
        page.evaluate("sim.show('atrasada')")
        wait_until(lambda: lookup_request("atrasada"), pump)
        try_question("final")
        pump(1000)
        assert not inbox
        assert all(click["id"] != "atrasada" for click in page.evaluate("sim.clicks"))

        auto.clear()
        try_question("manual", clicked=False)
        auto.set()

        page.evaluate("sim.show('foco')")
        wait_until(lambda: lookup_request("foco"), pump)
        obstruction_context = page.context.browser.new_context(no_viewport=True)
        obstruction = obstruction_context.new_page()
        obstruction.goto("about:blank")
        obstruction.bring_to_front()
        try:
            wait_until(lambda: foreground() not in (None, target_window), pump)
            pump(1000)
            assert all(click["id"] != "foco" for click in page.evaluate("sim.clicks"))
        finally:
            obstruction_context.close()
            page.bring_to_front()
        while inbox:
            assert not inbox.popleft().clicked
        page.evaluate("sim.blank()")
        pump(700)
        exact = try_question("final", source="Cache")
        assert exact.timing.ocr is None, "A repetição visual deve pular o OCR."
        initial_ports = {row["port"] for row in server.requests[:8]}
        assert len(initial_ports) == 1, server.requests
        assert len(page.evaluate("sim.clicks")) == 10
    finally:
        stop.set()
        thread.join(10)
        if faults:
            raise faults[0]
        assert not thread.is_alive(), "O monitor não encerrou."

    def summary(values):
        return {
            "min": round(min(values), 2),
            "mediana": round(statistics.median(values), 2),
            "max": round(max(values), 2),
        }

    cold = [row for row in reports if row["source"] == "API" and row["click_ms"] is not None]
    cached = [
        row for row in reports if row["source"] == "Cache" and row["steps"]["ocr"] is not None
    ]
    visual = [row for row in reports if row["source"] == "Cache" and row["steps"]["ocr"] is None]
    return {
        "summary": {
            "resolution": layout.monitor.as_mss(),
            "platform": os.name,
            "ocr_exact_and_correct_selection": f"{len(reports)}/{len(reports)}",
            "automatic_clicks": len(cold) + len(cached) + len(visual),
            "per_stage_api_ms": {
                name: summary([row["steps"][name] for row in cold]) for name in cold[0]["steps"]
            },
            "per_stage_cache_ms": {
                name: summary([row["steps"][name] for row in cached])
                for name in cached[0]["steps"]
                if cached[0]["steps"][name] is not None
            },
            "page_to_click_api_ms": summary([row["click_ms"] for row in cold]),
            "page_to_click_text_cache_ms": summary([row["click_ms"] for row in cached]),
            "page_to_click_visual_cache_ms": summary([row["click_ms"] for row in visual]),
            "warmup_ms": round(startup, 2),
            "initial_http_requests_on_one_connection": 8,
        },
        "questions": reports,
    }


if __name__ == "__main__":
    main()
