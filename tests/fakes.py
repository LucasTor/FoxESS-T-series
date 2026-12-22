"""Fake transports for driving the reader without real sockets or serial ports."""
import asyncio


class FakeWriter:
    """Minimal stand-in for an asyncio StreamWriter."""

    def __init__(self, on_write=None):
        self.closed = False
        self.written: list[bytes] = []
        self._on_write = on_write

    def write(self, data):
        self.written.append(bytes(data))
        if self._on_write is not None:
            self._on_write(bytes(data))

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    def is_closing(self):
        return self.closed

    async def wait_closed(self):
        return None

    def get_extra_info(self, name, default=None):
        return ("127.0.0.1", 502) if name in ("sockname", "peername") else default


class FakeTransport:
    """Hands out (reader, writer) pairs and records each connection.

    Set responder to a function taking the written bytes and returning the
    bytes to answer with (or None for silence) to act as a polled device.
    """

    def __init__(self, responder=None):
        self.connections: list[tuple[asyncio.StreamReader, FakeWriter]] = []
        self.connected = asyncio.Event()
        self.responder = responder

    async def open(self, *args, **kwargs):
        reader = asyncio.StreamReader()

        def respond(request):
            answer = self.responder(request) if self.responder is not None else None
            if answer:
                reader.feed_data(answer)

        writer = FakeWriter(respond)
        self.connections.append((reader, writer))
        self.connected.set()
        return reader, writer

    @property
    def reader(self) -> asyncio.StreamReader:
        return self.connections[-1][0]

    @property
    def written(self) -> list[bytes]:
        """Everything written, over all connections."""
        return [data for _, writer in self.connections for data in writer.written]


async def wait_for(condition, timeout=2.0):
    """Wait until condition() is true, yielding to the event loop."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)
