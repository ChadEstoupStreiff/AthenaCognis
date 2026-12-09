"""Thinking box: reasoning split from the answer, narration between tool calls kept apart."""

from controllers.ChatManager import SessionRun
from tools.chat_turn import Collector, delta_reasoning, read_gemini_parts
from tools.thinking import ThinkSplitter


def test_think_tags_are_split_even_when_cut_between_chunks() -> None:
    """
    Route <think> blocks to the reasoning, wherever the stream cuts the tags
    """
    splitter = ThinkSplitter()
    chunks = ["Sure. <th", "ink>let me", " check</thi", "nk>Here it is", " <"]
    pieces = [splitter.feed(chunk) for chunk in chunks] + [splitter.flush()]
    assert "".join(answer for answer, _ in pieces) == "Sure. Here it is <"
    assert "".join(thought for _, thought in pieces) == "let me check"


def test_collector_keeps_provider_reasoning_out_of_the_answer() -> None:
    """
    Send reasoning fields and thought parts to the thinking callback, the rest to the answer
    """
    answer: list[str] = []
    thoughts: list[str] = []
    collector = Collector(answer.append, thoughts.append)
    collector.add_thinking(delta_reasoning({"choices": [{"delta": {"reasoning_content": "weighing"}}]}))
    collector.add_text("<think>hmm</think>Done.")
    read_gemini_parts({"candidates": [{"content": {"parts": [{"text": "plan", "thought": True}]}}]}, collector)
    collector.close()
    assert "".join(answer) == "Done." and "".join(thoughts) == "weighinghmmplan"
    assert collector.text == "Done."


def test_text_between_tool_calls_moves_to_the_thinking_box() -> None:
    """
    Keep what the model said before its tool calls, but not the answer under review
    """
    run = SessionRun()
    run.append("Let me look up your projects.\n```tool\n{}")
    run.start_round()
    run.append("You have Alpha.")
    run.set_phase("checking")
    run.start_round()
    assert run.thinking == "Let me look up your projects.\n\n"
