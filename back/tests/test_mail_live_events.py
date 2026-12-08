import asyncio
import threading

from controllers.mail import live_events
from controllers.mail.live_events import MailEvent

EVENT = MailEvent("synced", "acc-1", 2)
SHORT_HEARTBEAT = 0.01


def test_event_is_formatted_as_server_sent_event() -> None:
    """
    Write the event name and JSON data, ended by a blank line

    Returns:
        None
    """
    text = EVENT.to_sse()
    assert text.startswith("event: mail\ndata: ")
    assert '"account_id": "acc-1"' in text
    assert text.endswith("\n\n")


async def first_chunks(count: int) -> list[str]:
    """
    Subscribe, publish from a worker thread and read the first stream chunks

    Args:
        count (int): chunks to read
    Returns:
        list[str]: chunks in order
    """
    subscription = live_events.subscribe()
    stream = live_events.event_stream(subscription, SHORT_HEARTBEAT)
    chunks = [await anext(stream)]
    worker = threading.Thread(target=live_events.publish, args=(EVENT,))
    worker.start()
    worker.join()
    while len(chunks) < count:
        chunks.append(await anext(stream))
    await stream.aclose()
    return chunks


def test_stream_sends_retry_then_events_published_from_threads() -> None:
    """
    Deliver an event published by a sync thread to the open stream

    Returns:
        None
    """
    chunks = asyncio.run(first_chunks(2))
    assert chunks[0].startswith("retry: ")
    assert chunks[1] == EVENT.to_sse()


async def heartbeat_then_close() -> tuple[str, int]:
    """
    Read a stream that receives nothing, then close it

    Returns:
        tuple[str, int]: second chunk and open subscriptions after closing
    """
    stream = live_events.event_stream(live_events.subscribe(), SHORT_HEARTBEAT)
    await anext(stream)
    chunk = await anext(stream)
    await stream.aclose()
    return chunk, len(live_events._SUBSCRIPTIONS)


def test_silent_stream_sends_heartbeats_and_unsubscribes_on_close() -> None:
    """
    Send a comment line while idle and forget the stream once closed

    Returns:
        None
    """
    chunk, remaining = asyncio.run(heartbeat_then_close())
    assert chunk == live_events.HEARTBEAT_LINE
    assert remaining == 0


def test_publish_drops_streams_whose_loop_is_closed() -> None:
    """
    Forget a stream left open when its event loop ended

    Returns:
        None
    """
    loop = asyncio.new_event_loop()
    subscription = live_events.Subscription(loop)
    live_events._SUBSCRIPTIONS.add(subscription)
    loop.close()
    live_events.publish(EVENT)
    assert subscription not in live_events._SUBSCRIPTIONS
