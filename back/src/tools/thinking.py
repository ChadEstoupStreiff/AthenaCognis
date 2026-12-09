"""Separate a model's reasoning from its answer in a text stream: <think>...</think> blocks, split anywhere."""

OPEN_TAG = "<think>"
CLOSE_TAG = "</think>"


def partial_tag_length(text: str, tag: str) -> int:
    """
    Length of the end of a text that could be the start of a tag cut by the stream

    Args:
        text (str): text received so far
        tag (str): tag to look for
    Returns:
        int: characters to hold back (0 when the end cannot start the tag)
    """
    for length in range(min(len(tag) - 1, len(text)), 0, -1):
        if tag.startswith(text[-length:]):
            return length
    return 0


class ThinkSplitter:
    """Stream filter routing text inside <think> blocks to the reasoning, the rest to the answer."""

    def __init__(self) -> None:
        """
        Start outside any block

        Returns:
            None
        """
        self._held = ""
        self._thinking = False

    def feed(self, chunk: str) -> tuple[str, str]:
        """
        Split one chunk (a tag cut between chunks is held until the next one)

        Args:
            chunk (str): streamed text
        Returns:
            tuple[str, str]: answer text and reasoning text released by this chunk
        """
        text = self._held + chunk
        self._held = ""
        answer, thought = "", ""
        while text:
            tag = CLOSE_TAG if self._thinking else OPEN_TAG
            index = text.find(tag)
            if index == -1:
                keep = partial_tag_length(text, tag)
                released, self._held = text[: len(text) - keep], text[len(text) - keep :]
                if self._thinking:
                    thought += released
                else:
                    answer += released
                break
            if self._thinking:
                thought += text[:index]
            else:
                answer += text[:index]
            text = text[index + len(tag) :]
            self._thinking = not self._thinking
        return answer, thought

    def flush(self) -> tuple[str, str]:
        """
        Release what was held back at the end of the stream

        Returns:
            tuple[str, str]: answer text and reasoning text
        """
        held, self._held = self._held, ""
        return ("", held) if self._thinking else (held, "")
