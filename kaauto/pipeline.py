from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from time import perf_counter

from mss import MSS

from .clicks import Clicker
from .domain import Answer, Layout, Question, Result, Settings, Timing
from .solver import Solver, SolverError
from .storage import Store
from .vision import (
    OCR,
    Image,
    Readout,
    Signature,
    ViewState,
    Vision,
    capture_screen,
    monitors,
    same_view,
)

MIN_OCR = 0.62
BLANK_RESET = 0.35


@dataclass
class Observation:
    epoch: int
    signature: Signature
    timing: Timing
    window: int | None
    fingerprint: str


class Monitor:
    def __init__(
        self,
        layout: Layout,
        settings: Settings,
        data_dir: Path,
        stop: Event,
        auto: Event,
        target_window: int | None,
        on_read: Callable[[Question], None],
        on_result: Callable[[Result], None],
        on_status: Callable[[str], None],
    ):
        self.layout, self.settings, self.data_dir = layout, settings, data_dir
        self.stop, self.auto, self.target_window = stop, auto, target_window
        self.on_read, self.on_result, self.on_status = on_read, on_result, on_status
        self.vision = Vision(layout)
        self.view = ViewState()
        self.last_identity: str | None = None
        self.attempts = 0
        self.retry_at = 0.0

    async def run(self) -> None:
        self.on_status("Carregando modelos OCR…")
        with ExitStack() as stack:
            executor = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            loop = asyncio.get_running_loop()
            ocr = await loop.run_in_executor(executor, OCR, self.data_dir / "models")
            if self.stop.is_set():
                return
            capture = stack.enter_context(MSS())
            screens = monitors(capture)
            if self.layout.monitor not in screens:
                raise ValueError("A configuração de tela mudou. Refazer a seleção.")
            store = Store(self.data_dir / "kaauto.sqlite3")
            stack.callback(store.close)
            clicker = self._clicker(capture)
            if clicker is not None:
                stack.callback(clicker.close)
            solver = Solver(self.settings)
            try:
                self.on_status("Monitorando a região selecionada")
                await self._watch(capture, ocr, executor, store, solver, clicker)
            finally:
                await solver.close()

    def _clicker(self, capture: MSS) -> Clicker | None:
        primary = capture.primary_monitor
        if not primary or any(
            self.layout.monitor.as_mss()[name] != primary[name]
            for name in ("left", "top", "width", "height")
        ):
            return None
        if self.target_window is None or sys.platform not in ("win32", "linux"):
            return None
        try:
            return Clicker(self.layout, self.target_window)
        except Exception:  # noqa: BLE001 - optional OS input backend
            return None

    async def _watch(
        self,
        capture: MSS,
        ocr: OCR,
        executor: ThreadPoolExecutor,
        store: Store,
        solver: Solver,
        clicker: Clicker | None,
    ) -> None:
        read: asyncio.Future[tuple[Readout, float]] | None = None
        observation: Observation | None = None
        solve: asyncio.Task[None] | None = None
        loop = asyncio.get_running_loop()
        try:
            while not self.stop.is_set():
                tick = perf_counter()
                frame = capture_screen(capture, self.vision.bounds)
                captured = perf_counter()
                signature = self.vision.signature(frame)
                if self.view.observe(signature, tick):
                    self.attempts = 0
                    self.retry_at = 0
                    if solve is not None and not solve.done():
                        solve.cancel()
                    if self.view.epoch > 1:
                        self.on_status("Verificando alteração na região…")
                detected = perf_counter()

                if solve is not None and solve.done():
                    if not solve.cancelled():
                        solve.result()
                    solve = None

                if read is not None and read.done():
                    readout, ocr_ms = read.result()
                    read = None
                    if observation.epoch == self.view.epoch:
                        observation.timing.ocr = ocr_ms
                        question = readout.question
                        if question.valid and question.ocr_confidence >= MIN_OCR:
                            solve = self._schedule(
                                observation, question, capture, store, solver, clicker
                            )
                        elif readout.blank:
                            if detected - self.view.since >= BLANK_RESET:
                                self.last_identity = None
                                self.on_read(question)
                                self.attempts = 3
                                self.on_status("Aguardando uma pergunta")
                            else:
                                self.retry_at = self.view.since + BLANK_RESET
                        else:
                            self.on_read(question)
                            self.retry_at = detected + 0.18
                            self.on_status("Leitura incompleta. Confira as regiões marcadas.")

                if (
                    read is None
                    and solve is None
                    and self.view.frames >= 2
                    and self.attempts < 3
                    and detected >= self.retry_at
                ):
                    window = clicker.current_window() if clicker and self.auto.is_set() else None
                    crops = self.vision.crops(frame)
                    start_cache = perf_counter()
                    fingerprint = self.vision.fingerprint(crops)
                    question = store.lookup_visual(self.settings.namespace, fingerprint)
                    observation = Observation(
                        self.view.epoch,
                        signature,
                        Timing(
                            capture=(captured - tick) * 1000,
                            detect=(detected - captured) * 1000,
                            stabilize=(tick - self.view.since) * 1000,
                            cache=(perf_counter() - start_cache) * 1000,
                        ),
                        window,
                        fingerprint,
                    )
                    if question is None:
                        read = loop.run_in_executor(executor, self._timed_read, ocr, crops)
                        self.attempts += 1
                    else:
                        solve = self._schedule(
                            observation, question, capture, store, solver, clicker
                        )
                delay = max(0.001, 1 / self.settings.fps - (perf_counter() - tick))
                if read is not None:
                    await asyncio.wait({read}, timeout=delay)
                else:
                    await asyncio.sleep(delay)
        finally:
            if solve is not None:
                solve.cancel()
                await asyncio.gather(solve, return_exceptions=True)
            if read is not None:
                await asyncio.gather(read, return_exceptions=True)

    def _schedule(
        self,
        observation: Observation,
        question: Question,
        capture: MSS,
        store: Store,
        solver: Solver,
        clicker: Clicker | None,
    ) -> asyncio.Task | None:
        self.attempts = 3
        if question.identity == self.last_identity:
            self.on_status("Pergunta já processada")
            return None
        self.on_read(question)
        return asyncio.create_task(
            self._resolve(observation, question, capture, store, solver, clicker)
        )

    @staticmethod
    def _timed_read(ocr: OCR, crops: tuple[Image, ...]) -> tuple[Readout, float]:
        started = perf_counter()
        result = ocr.read(crops)
        return result, (perf_counter() - started) * 1000

    async def _resolve(
        self,
        obs: Observation,
        question: Question,
        capture: MSS,
        store: Store,
        solver: Solver,
        clicker: Clicker | None,
    ) -> None:
        timing = obs.timing
        started = perf_counter()
        answer = store.lookup(self.settings.namespace, question)
        timing.cache += (perf_counter() - started) * 1000
        status = "Modo manual"
        clicked = False
        if answer is None:
            self.on_status("Consultando a API…")
            started = perf_counter()
            try:
                budget = self.settings.max_age - (started - self.view.since)
                answer = await asyncio.wait_for(solver.answer(question), budget)
            except SolverError as exc:
                status = str(exc)
            except TimeoutError:
                status = "O tempo máximo para responder expirou"
            timing.api = (perf_counter() - started) * 1000
        if self.stop.is_set() or self.view.epoch != obs.epoch:
            return
        if answer is not None:
            clicked, status = self._maybe_click(obs, question, answer, capture, clicker)
        timing.total = (perf_counter() - self.view.since) * 1000
        self.last_identity = question.identity
        result = Result(question, answer, timing, status, clicked)
        self.on_result(result)
        store.save(self.settings.namespace, result, obs.fingerprint)
        self.on_status(status)

    def _maybe_click(
        self,
        obs: Observation,
        question: Question,
        answer: Answer,
        capture: MSS,
        clicker: Clicker | None,
    ) -> tuple[bool, str]:
        if answer.index is None:
            return False, "A API ficou sem resposta conclusiva"
        if not self.auto.is_set():
            return False, "Modo manual"
        if min(question.ocr_confidence, answer.confidence) < self.settings.min_confidence:
            return False, "Confiança abaixo do limite para clicar"
        if clicker is None:
            return False, "Selecione as regiões com o quiz em foco na tela principal"
        if perf_counter() - self.view.since >= self.settings.max_age:
            return False, "O tempo máximo para clicar expirou"

        started = perf_counter()

        def still_safe() -> bool:
            fresh = capture_screen(capture, self.vision.bounds)
            return same_view(obs.signature, self.vision.signature(fresh), strict=True)

        def enabled() -> bool:
            return (
                not self.stop.is_set()
                and self.auto.is_set()
                and perf_counter() - self.view.since < self.settings.max_age
            )

        clicked, status = clicker.click(obs.window, answer.index, still_safe, enabled)
        obs.timing.click = (perf_counter() - started) * 1000
        return clicked, status
