"""Reads the emails the test server wrote to disk."""

import asyncio
import re
from pathlib import Path

from .conftest import MAIL

PASSWORD = "correct horse battery"


def letters(email: str) -> list[str]:
    files = sorted(Path(MAIL).glob("*.txt"), key=lambda f: int(f.stem))
    return [t for f in files if (t := f.read_text()).startswith(f"To: {email}\n")]


async def newest(email: str, count: int = 1) -> str:
    for _ in range(100):  # emails go out just after the reply
        if len(found := letters(email)) >= count:
            return found[-1]
        await asyncio.sleep(0.02)
    raise AssertionError(f"no email reached {email}")


async def emailed_code(email: str, count: int = 1) -> str:
    return re.search(r"^\d{6}$", await newest(email, count), re.MULTILINE)[0]
