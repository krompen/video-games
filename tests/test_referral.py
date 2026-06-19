"""Tests for the referral bonus logic."""

import aiosqlite
import pytest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch


async def test_referral_bonus_no_referrer(db, patch_bot):
    """No bonus when user has no referrer."""
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, internal_id, created_at) "
            "VALUES (1, 'u1', 0, NULL, 0, 'AA000001', ?)",
            (datetime.now().isoformat(),)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(1)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 1")
        row = await cur.fetchone()
    assert row[0] == 0


async def test_referral_bonus_already_paid(db, patch_bot):
    """No double bonus when referral_paid is already 1."""
    import bot as bot_module

    created = (datetime.now() - timedelta(hours=24)).isoformat()
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, internal_id, created_at) "
            "VALUES (10, 'ref', 100, NULL, 0, 'REF00001', ?)",
            (created,)
        )
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, internal_id, created_at) "
            "VALUES (11, 'u', 0, 10, 1, 'USR00002', ?)",
            (created,)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(11)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 10")
        row = await cur.fetchone()
    assert row[0] == 100  # unchanged


async def test_referral_bonus_too_young(db, patch_bot):
    """No bonus if the referred user was created less than REFERRAL_MIN_AGE_HOURS ago."""
    import bot as bot_module

    created = datetime.now().isoformat()
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, internal_id, created_at) "
            "VALUES (20, 'ref', 0, NULL, 0, 'REF00002', ?)",
            (created,)
        )
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, internal_id, created_at) "
            "VALUES (21, 'u', 0, 20, 0, 'USR00003', ?)",
            (created,)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(21)

    # Neither should receive diamonds
    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 20")
        assert (await cur.fetchone())[0] == 0
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 21")
        assert (await cur.fetchone())[0] == 0


async def test_referral_bonus_success(db, patch_bot):
    """Both referrer and referred get REFERRAL_BONUS when conditions are met."""
    import bot as bot_module

    created = (datetime.now() - timedelta(hours=bot_module.REFERRAL_MIN_AGE_HOURS + 1)).isoformat()
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, is_banned, internal_id, created_at) "
            "VALUES (30, 'referrer', 0, NULL, 0, 0, 'REF00003', ?)",
            (created,)
        )
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, is_banned, internal_id, created_at) "
            "VALUES (31, 'referred', 0, 30, 0, 0, 'USR00004', ?)",
            (created,)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(31)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 30")
        ref_diamonds = (await cur.fetchone())[0]
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 31")
        user_diamonds = (await cur.fetchone())[0]

    assert ref_diamonds == bot_module.REFERRAL_BONUS
    assert user_diamonds == bot_module.REFERRAL_BONUS


async def test_referral_bonus_banned_referrer(db, patch_bot):
    """No bonus when the referrer is banned."""
    import bot as bot_module

    created = (datetime.now() - timedelta(hours=bot_module.REFERRAL_MIN_AGE_HOURS + 1)).isoformat()
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, is_banned, internal_id, created_at) "
            "VALUES (40, 'banned_ref', 0, NULL, 0, 1, 'BAN00001', ?)",
            (created,)
        )
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, is_banned, internal_id, created_at) "
            "VALUES (41, 'u', 0, 40, 0, 0, 'USR00005', ?)",
            (created,)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(41)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 40")
        assert (await cur.fetchone())[0] == 0
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 41")
        assert (await cur.fetchone())[0] == 0


async def test_referral_bonus_self_referral_rejected(db, patch_bot):
    """No bonus when user_id == referrer_id."""
    import bot as bot_module

    created = (datetime.now() - timedelta(hours=bot_module.REFERRAL_MIN_AGE_HOURS + 1)).isoformat()
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, diamonds, referrer_id, referral_paid, is_banned, internal_id, created_at) "
            "VALUES (50, 'self', 0, 50, 0, 0, 'SLF00001', ?)",
            (created,)
        )
        await conn.commit()

    await bot_module.give_referral_bonus(50)

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 50")
        assert (await cur.fetchone())[0] == 0
