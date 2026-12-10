"""No-AI mode: a sentence no fixed phrase or skill takes gets one fixed line,
and no language model is called."""

import asyncio
from types import SimpleNamespace

from services import personal_build
from wingmen.wingman import Wingman


class _Benchmark:
    def start_snapshot(self, name):
        pass

    def finish_snapshot(self):
        pass


def _wingman(instant=(None, False), skills=()):
    wingman = Wingman.__new__(Wingman)
    wingman.said = []

    async def add_user_message(text, images=None):
        pass

    async def try_instant_activation(transcript):
        return instant

    async def add_assistant_message(text):
        wingman.said.append(text)

    async def llm_call(*args, **kwargs):
        raise AssertionError("the model was called")

    wingman.ensure_memory_initialized = lambda: None
    wingman.metrics = SimpleNamespace(start_turn_usage=lambda: None)
    wingman.add_user_message = add_user_message
    wingman.command_executor = SimpleNamespace(try_instant_activation=try_instant_activation)
    wingman.conversation = SimpleNamespace(add_assistant_message=add_assistant_message)
    wingman.skill_manager = SimpleNamespace(skills=list(skills))
    wingman.decision_gate = SimpleNamespace(active=False)
    wingman._llm_call = llm_call
    return wingman


def _ask(wingman, text):
    return asyncio.run(wingman._get_response_for_transcript(text, _Benchmark()))


def test_an_unknown_sentence_gets_the_fixed_line_without_a_model(monkeypatch):
    monkeypatch.setenv("WINGMAN_NO_AI", "1")
    wingman = _wingman()
    response, spoken, _, _ = _ask(wingman, "What is the weather like?")
    assert response == spoken == personal_build.NO_AI_REPLY
    assert wingman.said == [personal_build.NO_AI_REPLY]


def test_fixed_phrases_and_skill_shortcuts_still_answer(monkeypatch):
    monkeypatch.setenv("WINGMAN_NO_AI", "1")
    assert _ask(_wingman(instant=("Console open.", True)), "Open console")[0] == "Console open."

    async def shortcut(transcript):
        return "Timer set for 10 minutes."

    skill = SimpleNamespace(on_transcript_shortcut=shortcut, is_prepared=True, name="ScConsole")
    assert _ask(_wingman(skills=[skill]), "Set a timer for ten minutes")[0] == "Timer set for 10 minutes."


def test_a_command_without_a_line_of_its_own_stays_silent(monkeypatch):
    monkeypatch.setenv("WINGMAN_NO_AI", "1")
    assert _ask(_wingman(instant=(None, True)), "Landing gear")[0] is None
