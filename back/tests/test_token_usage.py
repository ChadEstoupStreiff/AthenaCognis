from tools.token_usage import (
    UsageMeter,
    read_claude_usage,
    read_gemini_usage,
    read_ollama_usage,
    read_openai_usage,
)


def test_openai_final_chunk_sets_both_counts() -> None:
    """
    Read prompt and completion tokens from the usage chunk

    Returns:
        None
    """
    meter = UsageMeter()
    read_openai_usage(meter, {"choices": [{"delta": {"content": "a"}}]})
    assert meter == UsageMeter()
    read_openai_usage(
        meter, {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 5}}
    )
    assert meter == UsageMeter(12, 5)


def test_openai_reads_groq_usage() -> None:
    """
    Read the usage Groq puts under x_groq

    Returns:
        None
    """
    meter = UsageMeter()
    read_openai_usage(
        meter, {"x_groq": {"usage": {"prompt_tokens": 3, "completion_tokens": 4}}}
    )
    assert meter == UsageMeter(3, 4)


def test_openai_ignores_null_usage() -> None:
    """
    Keep counts unset when a chunk carries usage: null

    Returns:
        None
    """
    meter = UsageMeter()
    read_openai_usage(meter, {"usage": None})
    assert meter == UsageMeter()


def test_claude_stream_adds_cache_input_and_takes_final_output() -> None:
    """
    Sum input with cache tokens at message_start, take output from message_delta

    Returns:
        None
    """
    meter = UsageMeter()
    start = {
        "type": "message_start",
        "message": {
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 100,
                "cache_read_input_tokens": 1000,
                "output_tokens": 1,
            }
        },
    }
    read_claude_usage(meter, start)
    assert meter == UsageMeter(1110, None)
    read_claude_usage(meter, {"type": "content_block_delta", "delta": {"text": "x"}})
    read_claude_usage(meter, {"type": "message_delta", "usage": {"output_tokens": 42}})
    assert meter == UsageMeter(1110, 42)


def test_claude_response_usage() -> None:
    """
    Read both counts from a non-streamed message

    Returns:
        None
    """
    meter = UsageMeter()
    read_claude_usage(meter, {"usage": {"input_tokens": 7, "output_tokens": 8}})
    assert meter == UsageMeter(7, 8)


def test_gemini_counts_thinking_as_output() -> None:
    """
    Add thoughts to candidates tokens

    Returns:
        None
    """
    meter = UsageMeter()
    read_gemini_usage(
        meter,
        {
            "usageMetadata": {
                "promptTokenCount": 20,
                "candidatesTokenCount": 6,
                "thoughtsTokenCount": 4,
            }
        },
    )
    assert meter == UsageMeter(20, 10)


def test_ollama_final_chunk() -> None:
    """
    Read Ollama's eval counts, ignoring chunks without them

    Returns:
        None
    """
    meter = UsageMeter()
    read_ollama_usage(meter, {"response": "a", "done": False})
    read_ollama_usage(meter, {"done": True, "prompt_eval_count": 9, "eval_count": 2})
    assert meter == UsageMeter(9, 2)
