from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from time import perf_counter

from mss import MSS

from .clicks import Clicker, focus_backend
from .discovery import LocatedQuiz, QuizSource, ScreenLocator, close_layout, panel_frame
from .domain import Answer, Question, Result, Settings, Timing, normalized
from .solver import Solver, SolverError, is_demo_api
from .storage import Store
from .vision import (
    OCR,
    Image,
    Readout,
    Signature,
    ViewState,
    Vision,
    capture_screen,
    same_view,
)

MIN_OCR = 0.62
BLANK_RESET = 0.35
SEARCHING = "Procurando o quiz na tela"
DEMO_MISMATCH = "Selecione uma API para o Kahoot"


@dataclass
class Observation:
    epoch: int
    signature: Signature
    timing: Timing
    window: int | None
    fingerprint: str


@dataclass(frozen=True)
class Sample:
    frame: Image
    signature: Signature
    capture_ms: float
    detect_ms: float


class Monitor:
    def __init__(
        self,
        settings: Settings,
        data_dir: Path,
        stop: Event,
        auto: Event,
        on_read: Callable[[Question], None],
        on_result: Callable[[Result], None],
        on_status: Callable[[str], None],
        on_location: Callable[[LocatedQuiz | None], None] = lambda location: None,
        on_preview: Callable[[Result | None], None] = lambda result: None,
    ):
        self.settings, self.data_dir = settings, data_dir
        self.stop, self.auto = stop, auto
        self.demo_api = is_demo_api(settings.url, settings.model)
        self.on_read, self.on_result, self.on_status = on_read, on_result, on_status
        self.on_location = on_location
        self.on_preview = on_preview
        self.location: LocatedQuiz | None = None
        self.vision: Vision | None = None
        self.next_scan = 0.0
        self.view = ViewState()
        self.last_identity: tuple[QuizSource, str] | None = None
        self.last_result: Result | None = None
        self.attempts = 0
        self.retry_at = 0.0

    async def run(self) -> None:
        self.on_status("Carregando modelos OCR…")
        with ExitStack() as stack:
            executor = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            solver = Solver(self.settings)
            warmup = asyncio.create_task(solver.warm_up()) if solver.ollama else None
            try:
                loop = asyncio.get_running_loop()
                ocr = await loop.run_in_executor(executor, OCR, self.data_dir / "models")
                if self.stop.is_set():
                    return
                capture = stack.enter_context(MSS())
                try:
                    focus = focus_backend()
                except Exception:  # noqa: BLE001 - capture can run without the platform focus backend
                    focus = None
                if focus is not None:
                    stack.callback(focus.close)
                locator = ScreenLocator(capture, focus)
                try:
                    clicker = Clicker(focus, locator.accepts_title) if focus else None
                except Exception:  # noqa: BLE001 - allow manual mode if OS input is unavailable
                    clicker = None
                store = Store(self.data_dir / "kaauto.sqlite3")
                stack.callback(store.close)
                self.on_status(SEARCHING)
                await self._watch(locator, ocr, executor, store, solver, clicker)
            finally:
                if warmup is not None:
                    warmup.cancel()
                    await asyncio.gather(warmup, return_exceptions=True)
                await solver.close()

    def _sample(self, locator: ScreenLocator, tick: float) -> Sample | None:
        vision = self.vision
        capture_ms = 0.0
        if vision is not None and tick < self.next_scan:
            frame = capture_screen(locator.capture, vision.bounds)
            capture_ms = (perf_counter() - tick) * 1000
            signature = vision.signature(frame)
            if self.view.baseline is None or same_view(self.view.baseline, signature):
                return Sample(
                    frame, signature, capture_ms, (perf_counter() - tick) * 1000 - capture_ms
                )
        elif vision is None and tick < self.next_scan:
            return None

        scan, survey_ms = locator.scan(self.location)
        capture_ms += survey_ms
        self.next_scan = perf_counter() + (0.20 if scan else 0.085)
        if scan is None:
            if self.location is not None:
                self.location = self.vision = None
                self.view = ViewState(epoch=self.view.epoch + 1)
                self.on_location(None)
                self.on_status(SEARCHING)
            return None

        location = scan.location
        if (
            self.location is None
            or self.location.window != location.window
            or self.location.source != location.source
            or not close_layout(self.location.layout, location.layout)
        ):
            self.location = location
            self.vision = Vision(location.layout)
            self.view = ViewState(epoch=self.view.epoch + 1)
            self.on_location(location)
            self.on_status("Quiz detectado")
        frame = panel_frame(scan.frame, self.location.layout)
        signature = self.vision.signature(frame)
        return Sample(frame, signature, capture_ms, (perf_counter() - tick) * 1000 - capture_ms)

    async def _watch(
        self,
        locator: ScreenLocator,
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
                sample = self._sample(locator, tick)
                if sample is None:
                    if solve is not None and not solve.done():
                        solve.cancel()
                    await asyncio.sleep(0.03)
                    continue
                if self.view.observe(sample.signature, tick):
                    self.on_preview(None)
                    self.attempts = 0
                    self.retry_at = 0
                    if solve is not None and not solve.done():
                        solve.cancel()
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
                                observation, question, locator, store, solver, clicker
                            )
                        elif readout.blank:
                            if detected - self.view.since >= BLANK_RESET:
                                self.last_identity = self.last_result = None
                                self.on_read(question)
                                self.attempts = 3
                                self.on_status("Aguardando uma pergunta")
                            else:
                                self.retry_at = self.view.since + BLANK_RESET
                        else:
                            self.on_read(question)
                            self.retry_at = detected + 0.18
                            self.on_status("Esperando o enunciado e as alternativas legíveis.")

                if (
                    read is None
                    and solve is None
                    and self.view.frames >= 2
                    and self.attempts < 3
                    and detected >= self.retry_at
                ):
                    window = None
                    if (
                        self.location.layout.monitor == locator.primary
                        and clicker
                        and self.auto.is_set()
                    ):
                        clicker.bind(self.location.layout, self.location.window)
                        window = clicker.current_window()
                    crops = self.vision.crops(sample.frame)
                    start_cache = perf_counter()
                    fingerprint = self.vision.fingerprint(crops)
                    question = store.lookup_visual(self.settings.namespace, fingerprint)
                    observation = Observation(
                        self.view.epoch,
                        sample.signature,
                        Timing(
                            capture=sample.capture_ms,
                            detect=sample.detect_ms,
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
                            observation, question, locator, store, solver, clicker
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
        locator: ScreenLocator,
        store: Store,
        solver: Solver,
        clicker: Clicker | None,
    ) -> asyncio.Task | None:
        self.attempts = 3
        if (self.location.source, question.identity) == self.last_identity and self.last_result:
            previous = self.last_result
            answer = previous.answer
            if answer is not None and answer.index is not None:
                text = normalized(previous.question.options[answer.index])
                options = tuple(map(normalized, question.options))
                answer = replace(answer, index=options.index(text))
            self.on_preview(replace(previous, question=question, answer=answer))
            self.on_status("Pergunta já processada")
            return None
        self.on_read(question)
        return asyncio.create_task(
            self._resolve(observation, question, locator, store, solver, clicker)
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
        locator: ScreenLocator,
        store: Store,
        solver: Solver,
        clicker: Clicker | None,
    ) -> None:
        timing = obs.timing
        answer = None
        clicked = False
        status = "Modo manual"
        if self.demo_api and self.location.source == "kahoot":
            status = DEMO_MISMATCH
        else:
            started = perf_counter()
            answer = store.lookup(self.settings.namespace, question)
            timing.cache += (perf_counter() - started) * 1000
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
            clicked, status = self._maybe_click(obs, question, answer, locator, clicker)
        timing.total = (perf_counter() - self.view.since) * 1000
        self.last_identity = (self.location.source, question.identity)
        result = Result(question, answer, timing, status, clicked)
        self.last_result = result
        self.on_result(result)
        store.save(self.settings.namespace, result, obs.fingerprint)
        self.on_status(status)

    def _maybe_click(
        self,
        obs: Observation,
        question: Question,
        answer: Answer,
        locator: ScreenLocator,
        clicker: Clicker | None,
    ) -> tuple[bool, str]:
        if answer.index is None:
            return False, "A API ficou sem resposta conclusiva"
        if not self.auto.is_set():
            return False, "Modo manual"
        if min(question.ocr_confidence, answer.confidence) < self.settings.min_confidence:
            return False, "Confiança abaixo do limite para clicar"
        if clicker is None or self.location.layout.monitor != locator.primary:
            return False, "Clique automático disponível na tela principal do Windows ou X11"
        if perf_counter() - self.view.since >= self.settings.max_age:
            return False, "O tempo máximo para clicar expirou"

        started = perf_counter()

        def still_safe() -> bool:
            fresh = locator.confirm(self.location)
            return fresh is not None and same_view(
                obs.signature, self.vision.signature(fresh), strict=True
            )

        def enabled() -> bool:
            return (
                not self.stop.is_set()
                and self.auto.is_set()
                and perf_counter() - self.view.since < self.settings.max_age
            )

        clicked, status = clicker.click(obs.window, answer.index, still_safe, enabled)
        obs.timing.click = (perf_counter() - started) * 1000
        return clicked, status
