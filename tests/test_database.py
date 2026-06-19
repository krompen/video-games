"""Tests for database initialisation and the ``log_action`` helper."""

import aiosqlite
import pytest


async def test_init_db_creates_users_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_content_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='content'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_tasks_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_support_tickets_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='support_tickets'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_support_messages_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='support_messages'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_promo_codes_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='promo_codes'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_packs_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='packs'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_pack_content_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='pack_content'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_user_packs_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='user_packs'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_creates_admin_logs_table(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='admin_logs'"
        )
        assert await cur.fetchone() is not None


async def test_init_db_is_idempotent(db):
    """Calling init_db twice must not raise."""
    import bot as bot_module

    await bot_module.init_db()


async def test_users_table_columns(db):
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("PRAGMA table_info(users)")
        columns = {row[1] for row in await cur.fetchall()}
    expected = {
        "user_id", "username", "diamonds", "last_bonus", "is_banned",
        "status", "referrer_id", "created_at", "referral_paid",
        "internal_id", "last_active",
    }
    assert expected.issubset(columns)


# --------------- log_action ---------------

async def test_log_action_inserts_record(db):
    import bot as bot_module

    await bot_module.log_action(123, "test_action", target_id=456, details="some detail", category="test")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT actor_id, action, target_id, details, category FROM admin_logs")
        row = await cur.fetchone()
    assert row is not None
    assert row[0] == 123
    assert row[1] == "test_action"
    assert row[2] == 456
    assert row[3] == "some detail"
    assert row[4] == "test"


async def test_log_action_defaults_category_to_general(db):
    import bot as bot_module

    await bot_module.log_action(1, "act")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT category FROM admin_logs")
        row = await cur.fetchone()
    assert row[0] == "general"


async def test_log_action_handles_missing_optional_fields(db):
    import bot as bot_module

    await bot_module.log_action(1, "act")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT target_id, details FROM admin_logs")
        row = await cur.fetchone()
    assert row[0] is None
    assert row[1] == ""
