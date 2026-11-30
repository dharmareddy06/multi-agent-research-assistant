import asyncio
import sys


def new_event_loop() -> asyncio.AbstractEventLoop:
    # psycopg's async mode does not support Windows' default Proactor loop.
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()
