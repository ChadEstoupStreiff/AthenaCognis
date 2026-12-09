"""Speed and duration of an answer."""

from controllers.assistant.generation_stats import GenerationMeter


class FakeClock:
    """Clock moved by hand."""

    def __init__(self) -> None:
        """
        Start at zero

        Returns:
            None
        """
        self.now = 0.0

    def __call__(self) -> float:
        """
        Read the time

        Returns:
            float: seconds
        """
        return self.now


def test_writing_time_starts_at_first_chunk_and_sums_rounds() -> None:
    """
    Skip the prompt-reading delay, add up rounds, and keep tool time in the full time only
    """
    clock = FakeClock()
    meter = GenerationMeter(clock)
    meter.start_round()
    clock.now = 2.0
    meter.chunk()
    clock.now = 3.0
    meter.chunk()
    clock.now = 4.0
    meter.end_round("hello world")
    clock.now = 10.0
    meter.start_round()
    clock.now = 11.0
    meter.end_round("bye")
    stats = meter.stats()
    assert stats.generation_seconds == 3.0
    assert stats.total_seconds == 11.0
    assert stats.output_tokens >= 3
