import threading
import time

import pytest
from fastapi.testclient import TestClient

from tutor import services
from tutor.store import Message
from tutor.vocabulary import Gloss, Word
from tutor.web import create_app


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    """The two services, without models."""

    def ask_tutor(learning, fluent, conversation, history):
        if history:
            return Message("tutor", "¿Y tú?", "*la cuenta*", corrected="La cuenta")
        return Message("tutor", "Hola.")

    for name, fake in {
        "check_ready": lambda: None,
        "warm_up": lambda: None,
        "ask_tutor": ask_tutor,
        "transcribe": lambda *_: Message("student", "El cuenta", language="es"),
        "gloss": lambda *_: Gloss(["Cześć."], [Word("hola", "cześć")]),
        "find_issues": lambda *_: [Word("la cuenta", "rachunek", "corrected")],
        "categorise": lambda words, *_: ["Other"] * len(words),
        "make_title": lambda *_: "Rachunek",
        "synthesise": lambda *_: b"RIFF",
    }.items():
        monkeypatch.setattr(services, name, fake)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def anna(client):
    created = client.post("/api/profiles", json={"name": " Anna ", "fluent": "pl"}).json()
    path = f"/api/profiles/{created['id']}/languages/es"
    assert client.put(path, json={"level": "A2"}).status_code == 200
    return client.post(f"{path}/switch").json()


def start(client, profile, **body):
    path = f"/api/profiles/{profile['id']}/conversations"
    created = client.post(path, json={"kind": "general", **body}).json()
    return f"/api/conversations/{created['id']}"


def settled(client, path):
    """The conversation when the background work is done."""
    deadline = time.monotonic() + 5
    while (data := client.get(path).json())["pending"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return data


def test_page_and_profiles(client, anna):
    assert "app.js" in client.get("/").text
    assert (anna["name"], anna["learning"], anna["level"]) == ("Anna", "es", "A2")
    again = client.post("/api/profiles", json={"name": "ANNA", "fluent": "en"})
    assert again.status_code == 409 and "already exists" in again.json()["detail"]
    native = client.put(f"/api/profiles/{anna['id']}/languages/pl", json={"level": "A1"})
    assert native.status_code == 422
    client.post(f"/api/profiles/{anna['id']}/select")
    assert client.get("/api/profiles").json()["last"] == anna["id"]


def test_other_sites_are_refused(client):
    foreign = {"origin": "http://example.com"}
    body = {"name": "x", "fluent": "pl"}
    assert client.post("/api/profiles", json=body, headers=foreign).status_code == 403
    assert client.get("/api/profiles", headers={"host": "example.com"}).status_code == 400
    own = {"origin": "http://localhost"}
    assert client.post("/api/profiles", json=body, headers=own).status_code == 200


def test_a_conversation(client, anna):
    path = start(client, anna)
    assert client.post(f"{path}/speech", content=b"x").status_code == 409
    assert client.post(f"{path}/reply").json()["text"] == "Hola."
    assert client.post(f"{path}/reply").status_code == 409
    assert client.post(f"{path}/speech", content=b"x").json()["message"]["role"] == "student"
    answer = client.post(f"{path}/reply").json()
    assert answer["note"] == [["la cuenta", True]]
    client.post(f"{path}/leave")
    data = settled(client, path)
    assert [m["role"] for m in data["messages"]] == ["tutor", "student", "tutor"]
    assert data["messages"][0]["translated"] == [["Hola.", "Cześć."]]
    assert data["words"] == [
        {"term": "la cuenta", "translation": "rachunek", "reason": "corrected"}
    ]
    assert (data["subject"], data["level"]) == ("Rachunek", "A2")
    words = client.post(f"/api/profiles/{anna['id']}/words").json()["groups"][0]["words"]
    assert {(w["term"], w["category"]) for w in words} == {
        ("la cuenta", "Other"), ("hola", "Other"),
    }
    client.post(f"{path}/words/remove", json={"terms": ["la cuenta"]})
    assert client.get(path).json()["words"] == []


def test_a_failed_job_is_reported_once(client, anna, monkeypatch):
    def fail(*_):
        raise services.ServiceError("not reachable")

    monkeypatch.setattr(services, "gloss", fail)
    path = start(client, anna)
    client.post(f"{path}/reply")
    assert "not reachable" in settled(client, path)["problem"]
    assert client.get(path).json()["problem"] == ""


def test_history_names_conversations(client, anna):
    path = start(client, anna)
    client.post(f"{path}/reply")
    client.post(f"{path}/speech", content=b"x")
    history = f"/api/profiles/{anna['id']}/conversations"
    deadline = time.monotonic() + 5
    while "Rachunek" not in client.get(history).json()["conversations"][0]["label"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_deleting_a_profile_drops_its_unfinished_work(client, anna, monkeypatch):
    release = threading.Event()

    def gloss(*_):
        release.wait(5)
        return Gloss(["x"], [Word("gato", "kot")])

    monkeypatch.setattr(services, "gloss", gloss)
    path = start(client, anna)
    client.post(f"{path}/reply")
    assert client.delete(f"/api/profiles/{anna['id']}").status_code == 200
    release.set()
    store = client.app.state.store
    deadline = time.monotonic() + 5
    while client.app.state.tutoring.background.pending():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert store.profiles() == []
    assert client.get(path).status_code == 404


def test_an_exercise(client, anna, monkeypatch):
    monkeypatch.setattr(services, "check_answer", lambda *_: (False, "why"))
    path = start(client, anna)
    client.post(f"{path}/reply")
    settled(client, path)
    profile = f"/api/profiles/{anna['id']}"
    (word,) = client.post(f"{profile}/rounds", json={"group": "All words"}).json()["words"]
    task = client.post(f"{profile}/tasks", json={"word": word, "kind": "translate"}).json()
    assert task["question"] == "cześć" and "expected" not in task
    answer = f"/api/tasks/{task['task']}/answer"
    assert client.post(answer, json={"text": "adiós"}).json()["correct"] is False
    assert client.post(answer, json={"text": "hola"}).status_code == 409
    for _ in range(2):
        client.post(f"/api/tasks/{task['task']}/overrule")
    (learned,) = client.app.state.store.learned_words(anna["id"], "es")
    assert (learned.correct, learned.failed) == (1, 0)


def test_speech_uses_the_voice_of_the_language(client, monkeypatch):
    voices = []
    monkeypatch.setattr(services, "synthesise", lambda t, v: voices.append(v) or b"RIFF")
    response = client.post("/api/speak", json={"text": "Hola", "language": "es"})
    assert response.headers["content-type"] == "audio/wav"
    assert voices == ["es_ES-davefx-medium"]
    assert client.post("/api/speak", json={"text": "x", "language": "xx"}).status_code == 422


def test_a_title_that_fails_is_not_asked_for_again_while_waiting(client, anna, monkeypatch):
    asked = []

    def fail(*_):
        asked.append(1)
        raise services.UnusableAnswer("x")

    monkeypatch.setattr(services, "make_title", fail)
    path = start(client, anna)
    client.post(f"{path}/reply")
    client.post(f"{path}/speech", content=b"x")
    history = f"/api/profiles/{anna['id']}/conversations"
    client.get(history)
    deadline = time.monotonic() + 5
    while client.get(f"{history}?name=false").json()["pending"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert len(asked) == 1


def test_words_to_revise_survive_another_failure(client, anna, monkeypatch):
    release = threading.Event()

    def gloss(*_):
        release.wait(5)
        raise services.ServiceError("not reachable")

    monkeypatch.setattr(services, "gloss", gloss)
    path = start(client, anna)
    client.post(f"{path}/reply")  # Its translation is running and will fail
    client.post(f"{path}/speech", content=b"x")
    client.post(f"{path}/reply")  # The words to revise wait behind it
    release.set()
    assert [w["term"] for w in settled(client, path)["words"]] == ["la cuenta"]


def test_leaving_during_a_turn_waits_for_it(client, anna, monkeypatch):
    path = start(client, anna)
    client.post(f"{path}/reply")
    client.post(f"{path}/speech", content=b"x")
    thinking, release = threading.Event(), threading.Event()

    def ask_tutor(*_):
        thinking.set()
        release.wait(5)
        return Message("tutor", "Bien.", "*la cuenta*", corrected="La cuenta")

    monkeypatch.setattr(services, "ask_tutor", ask_tutor)
    turn = threading.Thread(target=client.post, args=(f"{path}/reply",))
    turn.start()
    assert thinking.wait(5)
    client.post(f"{path}/leave")
    assert client.get(path).json()["pending"]
    release.set()
    turn.join(5)
    data = settled(client, path)
    assert data["subject"] == "Rachunek" and data["words"]
