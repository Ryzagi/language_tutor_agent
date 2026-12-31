"""How much of the process, and of the traffic the database's plan allows, the interface may use, so that the bot beside it
never waits for it and never stops with it. Counted in the process, as the Sender's buckets are: nothing here says
anything of a learner but how many requests he sent lately.

What a learner asks is counted by him, and with what all others ask. A request that nobody is known to stand behind yet,
a token to look up, a code, a sign-up or /hello, is counted by the address it comes from before anything is read for it.
Once a session is found the request is his alone: a carrier puts thousands of phones behind one address.

Every method that takes the instant takes a monotonic one and has no ``await``, so concurrent requests share these
safely."""

import asyncio
import logging
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import Generic, TypeVar
from weakref import WeakValueDictionary

log = logging.getLogger(__name__)

_MINUTE, _HOUR, _DAY = 60.0, 3600.0, 86_400.0

BURST, A_SECOND = 60, 1.0  # a learner's requests: each reads his notebook over a line that is paid for by the byte
A_DAY = 500  # and those of his day: far more than a day full of practice takes
ALL_A_DAY = 10_000  # of all learners: about 100 MB read, so 3 GB a month of the 5 that the database's plan allows
STRANGERS, STRANGERS_A_SECOND = 60, 0.1  # of one address, without a session that is found
SIGN_UPS_A_DAY = 10  # of one address
WRONG_CODES, WRONG_CODES_SECONDS = 10, 600.0  # of one address
ALL_WRONG_CODES = 3000  # of all addresses in the same time: not one of the 25^8 codes is to be found by trying
CONNECTIONS = 3  # of the ten in the pool (``coach.store.db``), for what learners do
_DOOR = 1  # and for finding out who asks. The others are always the bot's

# Where a proxy in front of the process stands: on this machine, or in a network of its own with it.
_NEAR = tuple(
    ip_network(near) for near in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")
)
_T = TypeVar("_T")


def address_of(peer: str | None, passed: Sequence[str]) -> str:
    """The address a request comes from, to count by. ``peer`` opened the connection and ``passed`` are its lines of
    X-Forwarded-For. A proxy in front of the process puts the address it was asked from at the end of them; whatever
    stands before that, and all of it when the peer is no such proxy, is the asker's own word. An IPv6 address stands
    for its /64, the least that one customer is given."""
    address = _read(peer or "")
    if address is None:
        return ""
    if any(address in near for near in _NEAR):
        address = _read(",".join(passed).rpartition(",")[2]) or address
    return str(ip_network((address, 64), strict=False)) if isinstance(address, IPv6Address) else str(address)


def _read(said: str) -> IPv4Address | IPv6Address | None:
    try:
        address = ip_address(said.strip())
    except ValueError:
        return None
    mapped = address.ipv4_mapped if isinstance(address, IPv6Address) else None
    return address if mapped is None else mapped


class Buckets:
    """For each key ``most`` requests at once, refilled ``a_second``."""

    def __init__(self, most: int, a_second: float) -> None:
        self.most, self._a_second = most, a_second
        self._left: dict[Hashable, tuple[float, float]] = {}  # by key: the requests left, and when that was counted
        self._tidied = 0.0

    def has(self, key: Hashable, now: float) -> bool:
        """Whether ``key`` has a request left."""
        return self._of(key, now) >= 1

    def take(self, key: Hashable, now: float) -> bool:
        """One request of ``key``; False when it has none left."""
        self._tidy(now)
        if not self.has(key, now):
            return False
        self._left[key] = (self._of(key, now) - 1, now)
        return True

    def give_back(self, key: Hashable, now: float) -> None:
        """One it took does not count."""
        self._left[key] = (min(float(self.most), self._of(key, now) + 1), now)

    def _of(self, key: Hashable, now: float) -> float:
        left, at = self._left.get(key, (float(self.most), now))
        return min(float(self.most), left + (now - at) * self._a_second)

    def _tidy(self, now: float) -> None:
        """A bucket that would be full again is the same as a new one. Those are dropped once a minute, and only the keys
        that asked lately are held."""
        if now - self._tidied >= _MINUTE:
            self._tidied = now
            self._left = {key: held for key, held in self._left.items() if self._of(key, now) < self.most}


class Kept(Generic[_T]):
    """What was read of the database last, for a minute. Nothing about a learner may be kept like this."""

    def __init__(self) -> None:
        self._held: tuple[_T, float] | None = None

    def get(self, now: float) -> _T | None:
        return self._held[0] if self._held is not None and now - self._held[1] < _MINUTE else None

    def put(self, value: _T, now: float) -> None:
        self._held = value, now

    def forget(self) -> None:
        self._held = None


class Turns:
    """One request of a key at a time: those of a learner, whose locked row sees to that anyway while each that waits for
    it holds a connection, and the lookups for an address, so that no crowd at one stands in front of all others."""

    def __init__(self) -> None:
        self._locks: WeakValueDictionary[Hashable, asyncio.Lock] = WeakValueDictionary()  # each lives while it is used

    def of(self, key: Hashable) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock


@dataclass(eq=False)
class Limits:
    bursts: Buckets = field(default_factory=lambda: Buckets(BURST, A_SECOND))  # by learner
    days: Buckets = field(default_factory=lambda: Buckets(A_DAY, A_DAY / _DAY))  # by learner
    everybody: Buckets = field(default_factory=lambda: Buckets(ALL_A_DAY, ALL_A_DAY / _DAY))
    strangers: Buckets = field(default_factory=lambda: Buckets(STRANGERS, STRANGERS_A_SECOND))  # by address
    sign_ups: Buckets = field(default_factory=lambda: Buckets(SIGN_UPS_A_DAY, SIGN_UPS_A_DAY / _DAY))  # by address
    wrong_codes: Buckets = field(  # by address
        default_factory=lambda: Buckets(WRONG_CODES, WRONG_CODES / WRONG_CODES_SECONDS)
    )
    all_wrong_codes: Buckets = field(
        default_factory=lambda: Buckets(ALL_WRONG_CODES, ALL_WRONG_CODES / WRONG_CODES_SECONDS)
    )
    turns: Turns = field(default_factory=Turns)  # by learner
    lookups: Turns = field(default_factory=Turns)  # by address
    sign_up: asyncio.Lock = field(default_factory=asyncio.Lock)  # one at a time, as the database has it anyway
    connections: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(CONNECTIONS))
    door: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(_DOOR))
    in_app: Kept[tuple[int, int]] = field(default_factory=Kept)  # what ``count_in_app`` gave
    _told: float | None = field(default=None, init=False)

    def of_learner(self, learner_id: int, now: float) -> bool:
        """One request of his; False when he, or everybody together, has asked too much."""
        return self.bursts.take(learner_id, now) and self.days.take(learner_id, now) and self.of_everybody(now)

    def of_everybody(self, now: float) -> bool:
        """One request of all learners'; that there is none left is logged once an hour."""
        if self.everybody.take(None, now):
            return True
        if self._told is None or now - self._told >= _HOUR:
            self._told = now
            log.error("the phone app has had its %d requests of the day: it is refused now", self.everybody.most)
        return False


def without_end() -> Limits:
    """For a developer's machine: nobody asks too much there."""
    free = Buckets(1_000_000_000, 1_000_000_000)
    return Limits(
        bursts=free,
        days=free,
        everybody=free,
        strangers=free,
        sign_ups=free,
        wrong_codes=free,
        all_wrong_codes=free,
    )
