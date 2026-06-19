import asyncio
import os
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest

# Ensure the repo root is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture()
def tmp_db(tmp_path):
    """Return a path to a temporary database file."""
    return str(tmp_path / "test_bot.db")


@pytest.fixture()
async def db(tmp_db):
    """Provide a fully initialised database for a single test.

    The fixture patches ``bot.DB_NAME`` so all functions in *bot.py* that
    call ``aiosqlite.connect(DB_NAME)`` automatically use the temp DB.
    """
    import bot as bot_module

    original = bot_module.DB_NAME
    bot_module.DB_NAME = tmp_db
    await bot_module.init_db()
    try:
        yield tmp_db
    finally:
        bot_module.DB_NAME = original


@pytest.fixture()
def mock_bot():
    """Return a ``MagicMock`` that pretends to be the ``Bot`` instance."""
    m = AsyncMock()
    m.send_message = AsyncMock()
    m.send_photo = AsyncMock()
    m.send_video = AsyncMock()
    m.get_chat_member = AsyncMock()
    m.get_me = AsyncMock(return_value=MagicMock(username="test_bot"))
    return m


@pytest.fixture()
def patch_bot(mock_bot):
    """Patch ``bot.bot`` with *mock_bot* for the duration of a test."""
    import bot as bot_module

    original = bot_module.bot
    bot_module.bot = mock_bot
    try:
        yield mock_bot
    finally:
        bot_module.bot = original
