from collections.abc import Iterator
from contextlib import contextmanager
from typing import ClassVar

import pytest

from controllers.mail import idle_watch
from controllers.mail.idle_watch import IdleResponse, InboxWatcher, MailIdleWatch
from controllers.mail.imap_client import ServerLogin
from controllers.mail.transport import AccountLink

LOGIN = ServerLogin("imap.x.org", 993, "me", "pw")
OTHER_LOGIN = ServerLogin("imap.x.org", 993, "me", "new-pw")
ACCOUNT_ID = "acc-1"
EXISTS: IdleResponse = (3, b"EXISTS")
STILL_HERE: IdleResponse = (b"OK", b"Still here")


class FakeClock:
    """Clock advancing by a fixed step on every read."""

    def __init__(self, step: float) -> None:
        """
        Start at zero

        Args:
            step (float): seconds added per read
        """
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        """
        Read then advance the time

        Returns:
            float: current time
        """
        value = self.now
        self.now += self.step
        return value


class FakeClient:
    """IDLE client answering canned idle_check / noop results."""

    def __init__(
        self,
        checks: list[list[IdleResponse]],
        noops: list[list[IdleResponse]] | None = None,
        watcher: "InboxWatcher | None" = None,
    ) -> None:
        """
        Store the answers; the watcher is stopped once they run out

        Args:
            checks (list[list[IdleResponse]]): idle_check answers in order
            noops (list[list[IdleResponse]] | None): noop answers in order
            watcher (InboxWatcher | None): stopped when answers run out
        """
        self.checks = checks
        self.noops = noops or []
        self.watcher = watcher
        self.calls: list[str] = []

    def idle(self) -> object:
        """
        Record IDLE

        Returns:
            object: None
        """
        self.calls.append("idle")
        return None

    def idle_check(self, timeout: float | None = None) -> list[IdleResponse]:
        """
        Return the next canned answer, stopping the watcher on the last one

        Args:
            timeout (float | None): unused
        Returns:
            list[IdleResponse]: answers
        """
        answer = self.checks.pop(0)
        if not self.checks and self.watcher is not None:
            self.watcher.stop()
        return answer

    def idle_done(self) -> object:
        """
        Record DONE

        Returns:
            object: None
        """
        self.calls.append("done")
        return None

    def noop(self) -> tuple[object, list[IdleResponse]]:
        """
        Return the next canned NOOP answer (nothing pending by default)

        Returns:
            tuple[object, list[IdleResponse]]: status and answers
        """
        self.calls.append("noop")
        return b"OK", self.noops.pop(0) if self.noops else []


def connector(client: FakeClient) -> idle_watch.Connector:
    """
    Build a connector always handing out the same client

    Args:
        client (FakeClient): client
    Returns:
        idle_watch.Connector: context manager factory
    """

    @contextmanager
    def connect(login: ServerLogin) -> Iterator[idle_watch.IdleClient]:
        """
        Yield the fake client

        Args:
            login (ServerLogin): unused
        Returns:
            Iterator[idle_watch.IdleClient]: client
        """
        yield client

    return connect


def make_watcher(client: FakeClient, synced: list[str], step: float = 1.0) -> InboxWatcher:
    """
    Build a watcher over a fake client, recording syncs

    Args:
        client (FakeClient): client
        synced (list[str]): receives the synced account ids
        step (float): clock step in seconds
    Returns:
        InboxWatcher: watcher (not started)
    """
    watcher = InboxWatcher(
        ACCOUNT_ID, LOGIN, synced.append, connector(client), FakeClock(step)
    )
    client.watcher = watcher
    return watcher


def test_announces_new_mail_only_on_exists() -> None:
    """
    Treat an EXISTS count as new mail, keep-alives and flag changes as nothing

    Returns:
        None
    """
    assert idle_watch.announces_new_mail([STILL_HERE, EXISTS])
    assert not idle_watch.announces_new_mail([STILL_HERE, (1, b"FETCH", (b"FLAGS", ()))])
    assert not idle_watch.announces_new_mail([])


def test_retry_delay_doubles_up_to_the_cap() -> None:
    """
    Back off exponentially, never beyond the maximum

    Returns:
        None
    """
    assert idle_watch.next_retry_delay(30.0) == 60.0
    assert idle_watch.next_retry_delay(idle_watch.RETRY_MAX_SECONDS) == idle_watch.RETRY_MAX_SECONDS


def test_only_imap_accounts_are_watched() -> None:
    """
    Skip Exchange accounts (no IDLE)

    Returns:
        None
    """
    links = {
        "imap": AccountLink("imap", "a@x.org", LOGIN, LOGIN),
        "ews": AccountLink("ews", "b@x.org", LOGIN, LOGIN),
    }
    assert idle_watch.imap_logins(links) == {"imap": LOGIN}


def test_new_mail_triggers_a_sync_then_idles_again() -> None:
    """
    Leave IDLE on EXISTS, sync, check nothing more is pending, then idle again

    Returns:
        None
    """
    synced: list[str] = []
    client = FakeClient([[STILL_HERE], [EXISTS], [STILL_HERE]])
    make_watcher(client, synced).watch(catch_up=False)
    assert synced == [ACCOUNT_ID]
    assert client.calls == ["idle", "done", "noop", "idle", "done"]


def test_mail_arriving_during_sync_triggers_another_sync() -> None:
    """
    Sync again when NOOP reports mail that came while syncing

    Returns:
        None
    """
    synced: list[str] = []
    client = FakeClient([[EXISTS], [STILL_HERE]], noops=[[EXISTS], []])
    make_watcher(client, synced).watch(catch_up=False)
    assert synced == [ACCOUNT_ID, ACCOUNT_ID]


def test_catch_up_syncs_before_idling() -> None:
    """
    Sync right after a reconnect (mail may have arrived while offline)

    Returns:
        None
    """
    synced: list[str] = []
    client = FakeClient([[STILL_HERE]])
    make_watcher(client, synced).watch(catch_up=True)
    assert synced == [ACCOUNT_ID]
    assert client.calls[0] == "noop"


def test_idle_is_renewed_before_the_server_timeout() -> None:
    """
    Re-issue IDLE once the renewal time passed, without syncing

    Returns:
        None
    """
    synced: list[str] = []
    step = idle_watch.IDLE_RENEW_SECONDS / 2
    client = FakeClient([[STILL_HERE], [STILL_HERE]])
    make_watcher(client, synced, step).watch(catch_up=False)
    assert synced == []
    assert client.calls == ["idle", "done", "idle", "done"]


def test_early_empty_answer_means_connection_lost() -> None:
    """
    Raise when idle_check returns nothing right away (server closed the socket)

    Returns:
        None
    """
    client = FakeClient([[], [STILL_HERE]])
    watcher = make_watcher(client, [], step=0.0)
    with pytest.raises(idle_watch.IdleConnectionLostError):
        watcher.watch(catch_up=False)
    assert client.calls == ["idle", "done"]


def test_unsupported_server_ends_the_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Stop for good when the server has no IDLE (timed sync covers it)

    Returns:
        None
    """

    @contextmanager
    def refuse(login: ServerLogin) -> Iterator[idle_watch.IdleClient]:
        """
        Fail like a server without IDLE

        Args:
            login (ServerLogin): unused
        Returns:
            Iterator[idle_watch.IdleClient]: never yields
        Raises:
            IdleUnsupportedError: always
        """
        raise idle_watch.IdleUnsupportedError(login.host)
        yield

    watcher = InboxWatcher(ACCOUNT_ID, LOGIN, lambda account_id: None, refuse)
    watcher.run()
    assert not watcher.stop_event.is_set()


def test_lost_connection_backs_off_then_reconnects_with_catch_up() -> None:
    """
    Wait, double the delay, reconnect and sync what was missed

    Returns:
        None
    """
    synced: list[str] = []
    attempts: list[int] = []

    @contextmanager
    def flaky(login: ServerLogin) -> Iterator[idle_watch.IdleClient]:
        """
        Fail the first connection, then hand out a client stopping the watcher

        Args:
            login (ServerLogin): unused
        Returns:
            Iterator[idle_watch.IdleClient]: client
        Raises:
            OSError: on the first attempt
        """
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("down")
        client = FakeClient([[STILL_HERE]], watcher=watcher)
        yield client

    watcher = InboxWatcher(ACCOUNT_ID, LOGIN, synced.append, flaky, FakeClock(1.0))
    watcher.retry_delay = 0.0
    watcher.run()
    assert len(attempts) == 2
    assert synced == [ACCOUNT_ID]
    assert watcher.retry_delay == idle_watch.RETRY_MIN_SECONDS


class StubWatcher(InboxWatcher):
    """Watcher whose start only records the call."""

    started: ClassVar[list[str]] = []

    def start(self) -> None:
        """Record the start instead of spawning a thread."""
        StubWatcher.started.append(self.account_id)


@pytest.fixture(autouse=True)
def reset_supervisor() -> Iterator[None]:
    """
    Empty the watcher registry around each test

    Returns:
        Iterator[None]: test body
    """
    MailIdleWatch.watchers = {}
    StubWatcher.started = []
    yield
    MailIdleWatch.watchers = {}


def test_reconcile_starts_new_restarts_changed_and_stops_removed() -> None:
    """
    Keep one watcher per account, restarted when its login changes

    Returns:
        None
    """
    MailIdleWatch.reconcile({"a": LOGIN, "b": LOGIN}, StubWatcher)
    first_a = MailIdleWatch.watchers["a"]
    first_b = MailIdleWatch.watchers["b"]
    MailIdleWatch.reconcile({"a": OTHER_LOGIN, "c": LOGIN}, StubWatcher)
    assert set(MailIdleWatch.watchers) == {"a", "c"}
    assert first_a.stop_event.is_set() and first_b.stop_event.is_set()
    assert MailIdleWatch.watchers["a"].login == OTHER_LOGIN
    assert StubWatcher.started == ["a", "b", "a", "c"]


def test_disabled_background_sync_watches_nothing() -> None:
    """
    Follow the Settings → Mail background sync switch

    Returns:
        None
    """
    targets = idle_watch.idle_targets(lambda key, default: False if key == "mail_auto_fetch" else default)
    assert targets == {}
