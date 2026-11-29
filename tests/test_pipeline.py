import asyncio
from threading import Event
from time import perf_counter
from unittest.mock import AsyncMock, Mock

from kaauto.discovery import LocatedQuiz
from kaauto.domain import Layout, Question, Rect, Settings, Timing
from kaauto.pipeline import DEMO_MISMATCH, Monitor, Observation
from kaauto.solver import DEMO_MODEL, DEMO_URL


def test_kahoot_is_transcribed_with_demo_config_without_answering(tmp_path):
    solutions = []
    monitor = Monitor(
        Settings(DEMO_URL, DEMO_MODEL, ""),
        tmp_path,
        Event(),
        Event(),
        Mock(),
        solutions.append,
        Mock(),
    )
    layout = Layout(
        Rect(50, 70, 600, 65),
        (Rect(50, 150, 280, 65), Rect(370, 150, 280, 65)),
        Rect(0, 0, 800, 600),
    )
    monitor.location = LocatedQuiz(layout, 1, 45, "kahoot")
    monitor.view.since = perf_counter()
    obs = Observation(monitor.view.epoch, (), Timing(), 45, "key")
    solver = Mock(answer=AsyncMock())
    store = Mock()
    q = Question("Qual é a capital do Brasil?", ("Manaus", "Brasília"), 0.98)
    asyncio.run(monitor._resolve(obs, q, Mock(), store, solver, None))
    solver.answer.assert_not_called()
    store.lookup.assert_not_called()
    assert solutions[0].status == DEMO_MISMATCH
    assert solutions[0].question == q
    assert solutions[0].answer is None and not solutions[0].clicked


def test_overlay_reuses_previous_result_without_reanswering_a_question(tmp_path):
    from kaauto.domain import Answer, Result

    previews = []
    monitor = Monitor(
        Settings(DEMO_URL, DEMO_MODEL, ""),
        tmp_path,
        Event(),
        Event(),
        Mock(),
        Mock(),
        Mock(),
        on_preview=previews.append,
    )
    layout = Layout(
        Rect(50, 70, 600, 65),
        (Rect(50, 150, 280, 65), Rect(370, 150, 280, 65)),
        Rect(0, 0, 800, 600),
    )
    monitor.location = LocatedQuiz(layout, 1, 45, "simulator")
    original = Question("Qual é a capital do Brasil?", ("Manaus", "Brasília"), 0.99)
    monitor.last_result = Result(original, Answer(1, 0.98), Timing(), "Modo manual")
    monitor.last_identity = ("simulator", original.identity)
    reordered = Question(original.prompt, ("Brasília", "Manaus"), 0.97)
    obs = Observation(monitor.view.epoch, (), Timing(), 45, "key")
    assert monitor._schedule(obs, reordered, Mock(), Mock(), Mock(), None) is None
    assert previews[0].answer.index == 0
    assert previews[0].question == reordered
