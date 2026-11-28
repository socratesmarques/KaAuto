from kaauto.domain import Answer, Question, Result, Timing
from kaauto.storage import Store


def test_cache_reorders_alternatives_and_survives_restart(tmp_path):
    path = tmp_path / "history.sqlite3"
    question = Question("Qual é a capital?", ("Recife", "Brasília", "Belém"), 0.95)
    store = Store(path)
    store.save("api|model", Result(question, Answer(1, 0.98), Timing(total=23.1), "Modo manual"))
    store.close()

    store = Store(path)
    try:
        replay = Question("Qual  é a capital?", ("Brasília", "Belém", "Recife"), 0.94)
        assert store.lookup("api|model", replay) == Answer(0, 0.98, "Cache")
        assert store.lookup("api|other", replay) is None
        assert store.history()[0]["answer"] == "Brasília"
        assert store.history()[0]["ms"] == 23.1
    finally:
        store.close()


def test_cache_preserves_case_and_ignores_uncertain_answers(tmp_path):
    store = Store(tmp_path / "history.sqlite3")
    try:
        question = Question("Qual é o composto?", ("Co", "CO"), 0.97)
        weak = Result(question, Answer(1, 0.57), Timing(total=52), "Confiança abaixo do limite")
        store.save("api", weak)
        assert store.lookup("api", question) is None
        strong = Result(question, Answer(1, 0.99), Timing(total=30), "Clique enviado")
        store.save("api", strong)
        assert store.lookup("api", Question(question.prompt, ("co", "CO"), 0.97)) is None
        assert store.lookup("api", Question(question.prompt, ("CO", "Co"), 0.97)).index == 0
        assert len(store.history()) == 2
    finally:
        store.close()


def test_visual_cache_is_persistent_and_scoped_to_provider(tmp_path):
    path = tmp_path / "history.sqlite3"
    question = Question("Quanto é 2 + 2?", ("4", "8"), 0.97)
    store = Store(path)
    store.save("api|model", Result(question, Answer(0, 0.99), Timing(), "Modo manual"), "frame")
    store.close()
    store = Store(path)
    try:
        assert store.lookup_visual("api|model", "frame") == question
        assert store.lookup_visual("api|model", "changed-frame") is None
        assert store.lookup_visual("api|other-model", "frame") is None
    finally:
        store.close()
