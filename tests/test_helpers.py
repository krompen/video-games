"""Tests for user helper / utility functions in bot.py."""

import aiosqlite
import pytest
from datetime import datetime


# --------------- get_user_info ---------------

async def test_get_user_info_existing_user(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, is_banned, status, internal_id) "
            "VALUES (1, 'alice', 50, 0, 'user', 'AAAA1111')"
        )
        await conn.commit()

    info = await bot_module.get_user_info(1)
    assert info["diamonds"] == 50
    assert info["is_banned"] == 0
    assert info["status"] == "user"
    assert info["internal_id"] == "AAAA1111"


async def test_get_user_info_nonexistent_user(db):
    import bot as bot_module

    info = await bot_module.get_user_info(999)
    assert info["diamonds"] == 0
    assert info["is_banned"] == 0
    assert info["status"] == "user"
    assert info["referrer_id"] is None
    assert info["internal_id"] is None


# --------------- check_banned ---------------

async def test_check_banned_returns_true_when_banned(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, is_banned, internal_id) VALUES (1, 'x', 1, 'BAN11111')"
        )
        await conn.commit()

    assert await bot_module.check_banned(1) is True


async def test_check_banned_returns_false_when_not_banned(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, is_banned, internal_id) VALUES (2, 'x', 0, 'OK111111')"
        )
        await conn.commit()

    assert await bot_module.check_banned(2) is False


async def test_check_banned_returns_false_for_unknown_user(db):
    import bot as bot_module

    assert await bot_module.check_banned(9999) is False


# --------------- is_staff ---------------

async def test_is_staff_returns_true_for_owner_id(db):
    import bot as bot_module

    assert await bot_module.is_staff(bot_module.OWNER_ID) is True


async def test_is_staff_returns_true_for_support_role(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, status, internal_id) VALUES (5, 'sup', 'support', 'SUP00001')"
        )
        await conn.commit()

    assert await bot_module.is_staff(5) is True


async def test_is_staff_returns_true_for_owner_role(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, status, internal_id) VALUES (6, 'own', 'owner', 'OWN00001')"
        )
        await conn.commit()

    assert await bot_module.is_staff(6) is True


async def test_is_staff_returns_false_for_regular_user(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, status, internal_id) VALUES (7, 'reg', 'user', 'USR00001')"
        )
        await conn.commit()

    assert await bot_module.is_staff(7) is False


# --------------- get_user_status ---------------

async def test_get_user_status_returns_owner_for_owner_id(db):
    import bot as bot_module

    assert await bot_module.get_user_status(bot_module.OWNER_ID) == "owner"


async def test_get_user_status_returns_stored_status(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, status, internal_id) VALUES (10, 'sup', 'support', 'STA00001')"
        )
        await conn.commit()

    assert await bot_module.get_user_status(10) == "support"


async def test_get_user_status_defaults_to_user(db):
    import bot as bot_module

    assert await bot_module.get_user_status(99999) == "user"


# --------------- generate_internal_id ---------------

async def test_generate_internal_id_returns_8_char_string(db):
    import bot as bot_module

    iid = await bot_module.generate_internal_id()
    assert isinstance(iid, str)
    assert len(iid) == 8


async def test_generate_internal_id_is_unique(db):
    import bot as bot_module

    ids = set()
    for _ in range(20):
        ids.add(await bot_module.generate_internal_id())
    assert len(ids) == 20


# --------------- get_or_create_user ---------------

async def test_get_or_create_user_creates_new_user(db):
    import bot as bot_module

    await bot_module.get_or_create_user(42, "bob")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT username, diamonds FROM users WHERE user_id = 42")
        row = await cur.fetchone()
    assert row is not None
    assert row[0] == "bob"
    assert row[1] == 0


async def test_get_or_create_user_does_not_duplicate(db):
    import bot as bot_module

    await bot_module.get_or_create_user(42, "bob")
    await bot_module.get_or_create_user(42, "bob_changed")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM users WHERE user_id = 42")
        count = (await cur.fetchone())[0]
    assert count == 1


async def test_get_or_create_user_sets_referrer(db):
    import bot as bot_module

    await bot_module.get_or_create_user(100, "ref_owner")
    await bot_module.get_or_create_user(101, "referred", referrer_id=100)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT referrer_id FROM users WHERE user_id = 101")
        row = await cur.fetchone()
    assert row[0] == 100


async def test_get_or_create_user_self_referral_ignored(db):
    import bot as bot_module

    await bot_module.get_or_create_user(200, "self")
    # Try to update referrer to self via second call
    await bot_module.get_or_create_user(200, "self", referrer_id=200)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT referrer_id FROM users WHERE user_id = 200")
        row = await cur.fetchone()
    # referrer should remain None since self-referral is rejected
    assert row[0] is None


async def test_get_or_create_user_assigns_internal_id(db):
    import bot as bot_module

    await bot_module.get_or_create_user(300, "intern")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT internal_id FROM users WHERE user_id = 300")
        row = await cur.fetchone()
    assert row[0] is not None
    assert len(row[0]) == 8


# --------------- update_last_active ---------------

async def test_update_last_active_sets_timestamp(db):
    import bot as bot_module

    await bot_module.get_or_create_user(400, "active_user")
    await bot_module.update_last_active(400)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT last_active FROM users WHERE user_id = 400")
        row = await cur.fetchone()
    assert row[0] is not None
    # Should be a valid ISO-format timestamp
    datetime.fromisoformat(row[0])
