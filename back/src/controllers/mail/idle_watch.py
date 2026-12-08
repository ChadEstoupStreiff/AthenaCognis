"""Push mail: IMAP IDLE on each account's inbox, syncing as soon as the server announces mail."""

import logging
import ssl
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import ClassVar, Protocol

from imapclient import IMAPClient  # type: ignore[import-untyped]
from imapclient.exceptions import IMAPClientError  # type: ignore[import-untyped]

from controllers.mail import auto_fetch, service, store
from controllers.mail.imap_client import IMAP_SSL_PORT, TIMEOUT_SECONDS, ServerLogin
from controllers.mail.transport import AccountLink

IDLE_CAPABILITY = "IDLE"
INBOX = "INBOX"
IMAP_PROTOCOL = "imap"
# Untagged answer sent when the mailbox size changes (new mail arrived).
NEW_MAIL_RESPONSE = b"EXISTS"
# RFC 2177 asks to re-issue IDLE before 29 minutes; NAT routers often drop silent links sooner.
IDLE_RENEW_SECONDS = 10 * 60
# Longest wait for a server answer before checking whether the watcher was stopped.
IDLE_CHECK_SECONDS = 30.0
# An empty answer faster than this means the server closed the connection (EOF).
EARLY_EMPTY_SECONDS = IDLE_CHECK_SECONDS / 2
RETRY_MIN_SECONDS = 30.0
RETRY_MAX_SECONDS = 900.0
# How often the account list is re-read to start/stop watchers.
RECONCILE_SECONDS = 60.0

IdleResponse = tuple[object, ...]
SyncCallback = Callable[[str], None]
Clock = Callable[[], float]

logger = logging.getLogger(__name__)


class IdleClient(Protocol):
    """IMAP commands a watcher needs (IMAPClient subset)."""

    def idle(self) -> object:
        """
        Enter IDLE mode

        Returns:
            object: server answer
        """

    def idle_check(self, timeout: float | None = None) -> list[IdleResponse]:
        """
        Wait for untagged answers while idling

        Args:
            timeout (float | None): longest wait in seconds
        Returns:
            list[IdleResponse]: parsed answers, empty when none came
        """

    def idle_done(self) -> object:
        """
        Leave IDLE mode

        Returns:
            object: server answer
        """

    def noop(self) -> tuple[object, list[IdleResponse]]:
        """
        Ask the server for pending mailbox updates

        Returns:
            tuple[object, list[IdleResponse]]: status text and untagged answers
        """


Connector = Callable[[ServerLogin], AbstractContextManager[IdleClient]]


class IdleUnsupportedError(Exception):
    """Server does not offer IDLE: the account stays on timed sync."""


class IdleConnectionLostError(Exception):
    """Server closed the connection while idling."""


WATCH_ERRORS = (IMAPClientError, OSError, IdleConnectionLostError)


def announces_new_mail(responses: Sequence[IdleResponse]) -> bool:
    """
    Tell whether server answers announce new mail

    Args:
        responses (Sequence[IdleResponse]): untagged answers, e.g. (3, b"EXISTS")
    Returns:
        bool: True when one of them is an EXISTS count
    """
    return any(len(response) >= 2 and response[1] == NEW_MAIL_RESPONSE for response in responses)


def next_retry_delay(delay: float) -> float:
    """
    Double the reconnect delay, capped

    Args:
        delay (float): last delay in seconds
    Returns:
        float: next delay in seconds
    """
    return min(RETRY_MAX_SECONDS, delay * 2)


def imap_logins(links: dict[str, AccountLink]) -> dict[str, ServerLogin]:
    """
    Keep the incoming servers of IMAP accounts (Exchange has no IDLE)

    Args:
        links (dict[str, AccountLink]): servers per account id
    Returns:
        dict[str, ServerLogin]: IMAP login per account id
    """
    return {
        account_id: link.incoming
        for account_id, link in links.items()
        if link.protocol == IMAP_PROTOCOL
    }


def _open_client(login: ServerLogin) -> IMAPClient:
    """
    Connect and log in (implicit SSL on 993, STARTTLS otherwise)

    Args:
        login (ServerLogin): server
    Returns:
        IMAPClient: logged-in client
    """
    context = ssl.create_default_context()
    implicit_ssl = login.port == IMAP_SSL_PORT
    client = IMAPClient(
        login.host,
        port=login.port,
        ssl=implicit_ssl,
        ssl_context=context,
        timeout=TIMEOUT_SECONDS,
    )
    if not implicit_ssl:
        client.starttls(context)
    client.login(login.username, login.password)
    return client


@contextmanager
def idle_session(login: ServerLogin) -> Iterator[IdleClient]:
    """
    Open a client with the inbox selected read-only, logged out at the end

    Args:
        login (ServerLogin): server
    Returns:
        Iterator[IdleClient]: client ready to idle
    Raises:
        IdleUnsupportedError: when the server has no IDLE capability
    """
    client = _open_client(login)
    try:
        if not client.has_capability(IDLE_CAPABILITY):
            raise IdleUnsupportedError(login.host)
        client.select_folder(INBOX, readonly=True)
        yield client
    finally:
        try:
            client.logout()
        except WATCH_ERRORS as error:
            logger.debug("IMAP logout of %s failed: %s", login.host, error)


def sync_inbox(account_id: str) -> None:
    """
    Sync an account after the server announced new mail

    Args:
        account_id (str): account id
    """
    try:
        result = service.sync_account(account_id)
    except store.NotFoundError:
        logger.info("Account %s removed, skipping push sync", account_id)
        return
    auto_fetch.log_failures([result])


class InboxWatcher:
    """Thread idling on one account's inbox, reconnecting with backoff."""

    def __init__(
        self,
        account_id: str,
        login: ServerLogin,
        on_new_mail: SyncCallback = sync_inbox,
        connect: Connector = idle_session,
        clock: Clock = time.monotonic,
    ) -> None:
        """
        Prepare a watcher (not started)

        Args:
            account_id (str): account id
            login (ServerLogin): incoming server
            on_new_mail (SyncCallback): called with the account id when mail arrives
            connect (Connector): opens a client ready to idle
            clock (Clock): monotonic clock
        """
        self.account_id = account_id
        self.login = login
        self.on_new_mail = on_new_mail
        self.connect = connect
        self.clock = clock
        self.stop_event = threading.Event()
        self.retry_delay = RETRY_MIN_SECONDS
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        """Run the watcher in a daemon thread."""
        self.thread = threading.Thread(
            target=self.run, name=f"mail-idle-{self.account_id}", daemon=True
        )
        self.thread.start()

    def stop(self) -> None:
        """Ask the watcher to end (within IDLE_CHECK_SECONDS)."""
        self.stop_event.set()

    def run(self) -> None:
        """Watch until stopped or the server turns out to have no IDLE."""
        catch_up = False
        while not self.stop_event.is_set():
            try:
                self.watch(catch_up)
            except IdleUnsupportedError:
                logger.info("%s: no IMAP IDLE, mail stays on timed sync", self.account_id)
                return
            except WATCH_ERRORS as error:
                logger.warning("IDLE on %s lost: %s", self.account_id, error)
                self.back_off()
                catch_up = True
            except Exception:  # keep watching; a sync crash must not end push mail
                logger.exception("IDLE watcher of %s crashed", self.account_id)
                self.back_off()
                catch_up = True

    def back_off(self) -> None:
        """Wait before reconnecting, doubling the next delay."""
        self.stop_event.wait(self.retry_delay)
        self.retry_delay = next_retry_delay(self.retry_delay)

    def watch(self, catch_up: bool) -> None:
        """
        Idle on one connection, syncing on each new mail, until stopped

        Args:
            catch_up (bool): sync first (mail may have arrived while disconnected)
        Raises:
            IdleUnsupportedError: when the server has no IDLE capability
            IdleConnectionLostError: when the server closes the connection
        """
        with self.connect(self.login) as client:
            self.retry_delay = RETRY_MIN_SECONDS
            pending = catch_up
            while not self.stop_event.is_set():
                if pending:
                    self.on_new_mail(self.account_id)
                    # Mail that came during the sync is reported on the next command.
                    pending = announces_new_mail(client.noop()[1])
                    continue
                pending = self.idle_once(client)

    def idle_once(self, client: IdleClient) -> bool:
        """
        Run one IDLE command until new mail, renewal time or stop

        Args:
            client (IdleClient): connected client
        Returns:
            bool: True when the server announced new mail
        Raises:
            IdleConnectionLostError: when the server closes the connection
        """
        client.idle()
        try:
            return self.wait_for_new_mail(client)
        finally:
            client.idle_done()

    def wait_for_new_mail(self, client: IdleClient) -> bool:
        """
        Read IDLE answers until one announces new mail

        Args:
            client (IdleClient): idling client
        Returns:
            bool: True on new mail, False on renewal time or stop
        Raises:
            IdleConnectionLostError: when the server closes the connection
        """
        started = self.clock()
        while not self.stop_event.is_set() and self.clock() - started < IDLE_RENEW_SECONDS:
            check_started = self.clock()
            responses = client.idle_check(timeout=IDLE_CHECK_SECONDS)
            if announces_new_mail(responses):
                return True
            if not responses and self.clock() - check_started < EARLY_EMPTY_SECONDS:
                raise IdleConnectionLostError(self.login.host)
        return False


WatcherFactory = Callable[[str, ServerLogin], InboxWatcher]
SettingReader = auto_fetch.SettingReader


def idle_targets(read: SettingReader) -> dict[str, ServerLogin]:
    """
    List the accounts to watch (none while background sync is off in Settings → Mail)

    Args:
        read (SettingReader): setting getter (key, default)
    Returns:
        dict[str, ServerLogin]: IMAP login per account id
    """
    if not auto_fetch.read_schedule(read).enabled:
        return {}
    with store.session_scope() as session:
        links = {account.id: store.link_of(account) for account in store.list_accounts(session)}
    return imap_logins(links)


class MailIdleWatch:
    """Daemon thread keeping one inbox watcher per IMAP account."""

    watchers: ClassVar[dict[str, InboxWatcher]] = {}
    thread: ClassVar[threading.Thread | None] = None

    @classmethod
    def reconcile(
        cls, targets: dict[str, ServerLogin], factory: WatcherFactory = InboxWatcher
    ) -> None:
        """
        Stop watchers of removed/changed accounts, start the missing ones

        Args:
            targets (dict[str, ServerLogin]): accounts to watch
            factory (WatcherFactory): builds a watcher
        """
        for account_id, watcher in list(cls.watchers.items()):
            if targets.get(account_id) != watcher.login:
                watcher.stop()
                del cls.watchers[account_id]
        for account_id, login in targets.items():
            if account_id not in cls.watchers:
                watcher = factory(account_id, login)
                watcher.start()
                cls.watchers[account_id] = watcher

    @classmethod
    def start(cls, read: SettingReader) -> None:
        """
        Start the supervisor thread once

        Args:
            read (SettingReader): setting getter (key, default)
        """
        if cls.thread is not None and cls.thread.is_alive():
            return
        cls.thread = threading.Thread(target=cls.run, args=(read,), name="mail-idle", daemon=True)
        cls.thread.start()

    @classmethod
    def run(cls, read: SettingReader) -> None:
        """
        Re-read the accounts forever

        Args:
            read (SettingReader): setting getter (key, default)
        """
        while True:
            try:
                cls.reconcile(idle_targets(read))
            except Exception:  # keep the thread alive; settings reads raise HTTPException
                logger.exception("Mail IDLE supervisor failed")
            time.sleep(RECONCILE_SECONDS)
