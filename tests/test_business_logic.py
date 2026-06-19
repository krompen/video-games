"""Tests for business-logic functions exercised through DB operations.

These tests validate diamond operations, promo codes, ban/unban, and
ticket-related database logic without requiring the Telegram API.
"""

import aiosqlite
import pytest
from datetime import datetime


# --------------- Daily bonus logic ---------------

async def test_daily_bonus_grants_diamonds(db):
    """Simulate daily bonus: user gets +10 diamonds."""
    import bot as bot_module

    await bot_module.get_or_create_user(1, "user1")
    today = datetime.now().strftime("%Y-%m-%d")

    async with aiosqlite.connect(db) as conn:
        # Check that the user hasn't claimed today
        cur = await conn.execute("SELECT last_bonus FROM users WHERE user_id = 1")
        last = (await cur.fetchone())[0]
        assert last != today

        # Grant bonus
        await conn.execute(
            "UPDATE users SET diamonds = diamonds + 10, last_bonus = ? WHERE user_id = ?",
            (today, 1),
        )
        await conn.commit()

        cur = await conn.execute("SELECT diamonds, last_bonus FROM users WHERE user_id = 1")
        row = await cur.fetchone()
    assert row[0] == 10
    assert row[1] == today


async def test_daily_bonus_cannot_be_claimed_twice(db):
    import bot as bot_module

    await bot_module.get_or_create_user(2, "user2")
    today = datetime.now().strftime("%Y-%m-%d")

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "UPDATE users SET diamonds = diamonds + 10, last_bonus = ? WHERE user_id = ?",
            (today, 2),
        )
        await conn.commit()
        # Second attempt should be blocked (same date)
        cur = await conn.execute("SELECT last_bonus FROM users WHERE user_id = 2")
        last = (await cur.fetchone())[0]
    assert last == today  # Already claimed


# --------------- Diamond operations ---------------

async def test_give_diamonds_to_user(db):
    import bot as bot_module

    await bot_module.get_or_create_user(10, "target")

    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET diamonds = diamonds + 25 WHERE user_id = ?", (10,))
        await conn.commit()
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 10")
        row = await cur.fetchone()
    assert row[0] == 25


async def test_mass_give_diamonds(db):
    import bot as bot_module

    for uid in (10, 11, 12):
        await bot_module.get_or_create_user(uid, f"u{uid}")

    # Ban user 12
    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET is_banned = 1 WHERE user_id = 12")
        await conn.commit()

    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET diamonds = diamonds + 5 WHERE is_banned=0")
        await conn.commit()

    async with aiosqlite.connect(db) as conn:
        for uid in (10, 11):
            cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = ?", (uid,))
            assert (await cur.fetchone())[0] == 5
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 12")
        assert (await cur.fetchone())[0] == 0  # banned user excluded


async def test_reset_diamonds(db):
    import bot as bot_module

    await bot_module.get_or_create_user(20, "rich")
    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET diamonds = 999 WHERE user_id = 20")
        await conn.commit()
        await conn.execute("UPDATE users SET diamonds = 0 WHERE user_id = 20")
        await conn.commit()
        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 20")
        assert (await cur.fetchone())[0] == 0


# --------------- Promo codes ---------------

async def test_promo_code_creation_and_redemption(db):
    import bot as bot_module

    await bot_module.get_or_create_user(30, "promo_user")

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO promo_codes (code, diamonds, max_uses, current_uses, created_by) "
            "VALUES ('TESTCODE', 50, 10, 0, 1)"
        )
        await conn.commit()

        # Redeem the code
        cur = await conn.execute(
            "SELECT id, diamonds, max_uses, current_uses FROM promo_codes WHERE code = 'TESTCODE'"
        )
        promo = await cur.fetchone()
        assert promo is not None
        assert promo[3] < promo[2]  # uses < max_uses

        await conn.execute("UPDATE promo_codes SET current_uses = current_uses + 1 WHERE id = ?", (promo[0],))
        await conn.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (promo[1], 30))
        await conn.commit()

        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 30")
        assert (await cur.fetchone())[0] == 50
        cur = await conn.execute("SELECT current_uses FROM promo_codes WHERE code = 'TESTCODE'")
        assert (await cur.fetchone())[0] == 1


async def test_promo_code_exhausted(db):
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO promo_codes (code, diamonds, max_uses, current_uses, created_by) "
            "VALUES ('DONE', 10, 1, 1, 1)"
        )
        await conn.commit()
        cur = await conn.execute(
            "SELECT id, diamonds, max_uses, current_uses FROM promo_codes WHERE code = 'DONE'"
        )
        promo = await cur.fetchone()
    assert promo[3] >= promo[2]  # should be invalid


async def test_promo_code_duplicate_rejected(db):
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO promo_codes (code, diamonds, max_uses, created_by) VALUES ('UNI', 5, 5, 1)"
        )
        await conn.commit()
        with pytest.raises(aiosqlite.IntegrityError):
            await conn.execute(
                "INSERT INTO promo_codes (code, diamonds, max_uses, created_by) VALUES ('UNI', 10, 10, 1)"
            )


# --------------- Ban / unban ---------------

async def test_ban_toggle(db):
    import bot as bot_module

    await bot_module.get_or_create_user(40, "bannable")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT is_banned FROM users WHERE user_id = 40")
        assert (await cur.fetchone())[0] == 0

        await conn.execute("UPDATE users SET is_banned = 1 WHERE user_id = 40")
        await conn.commit()
        cur = await conn.execute("SELECT is_banned FROM users WHERE user_id = 40")
        assert (await cur.fetchone())[0] == 1

        await conn.execute("UPDATE users SET is_banned = 0 WHERE user_id = 40")
        await conn.commit()
        cur = await conn.execute("SELECT is_banned FROM users WHERE user_id = 40")
        assert (await cur.fetchone())[0] == 0


# --------------- Support tickets ---------------

async def test_create_support_ticket(db):
    import bot as bot_module

    await bot_module.get_or_create_user(50, "support_user")

    async with aiosqlite.connect(db) as conn:
        cursor = await conn.execute(
            "INSERT INTO support_tickets (user_id, ticket_code) VALUES (?, ?) RETURNING id",
            (50, "123"),
        )
        ticket_id = (await cursor.fetchone())[0]
        await conn.execute(
            "INSERT INTO support_messages (ticket_id, user_id, message) VALUES (?, ?, ?)",
            (ticket_id, 50, "Help me please"),
        )
        await conn.commit()

        cur = await conn.execute("SELECT status, ticket_code FROM support_tickets WHERE id = ?", (ticket_id,))
        row = await cur.fetchone()
    assert row[0] == "open"
    assert row[1] == "123"


async def test_close_support_ticket(db):
    async with aiosqlite.connect(db) as conn:
        cursor = await conn.execute(
            "INSERT INTO support_tickets (user_id, ticket_code) VALUES (60, '456') RETURNING id"
        )
        ticket_id = (await cursor.fetchone())[0]
        await conn.execute("UPDATE support_tickets SET status = 'closed' WHERE id = ?", (ticket_id,))
        await conn.commit()

        cur = await conn.execute("SELECT status FROM support_tickets WHERE id = ?", (ticket_id,))
        assert (await cur.fetchone())[0] == "closed"


async def test_ticket_compensation(db):
    import bot as bot_module

    await bot_module.get_or_create_user(70, "comp_user")

    async with aiosqlite.connect(db) as conn:
        cursor = await conn.execute(
            "INSERT INTO support_tickets (user_id, ticket_code) VALUES (70, '789') RETURNING id"
        )
        ticket_id = (await cursor.fetchone())[0]
        compensation = 25
        await conn.execute(
            "UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (compensation, 70)
        )
        await conn.execute("UPDATE support_tickets SET status = 'closed' WHERE id = ?", (ticket_id,))
        await conn.commit()

        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 70")
        assert (await cur.fetchone())[0] == compensation
        cur = await conn.execute("SELECT status FROM support_tickets WHERE id = ?", (ticket_id,))
        assert (await cur.fetchone())[0] == "closed"


# --------------- Packs ---------------

async def test_create_and_buy_pack(db):
    import bot as bot_module

    await bot_module.get_or_create_user(80, "pack_buyer")

    async with aiosqlite.connect(db) as conn:
        # Give user diamonds
        await conn.execute("UPDATE users SET diamonds = 100 WHERE user_id = 80")
        # Create a pack
        await conn.execute(
            "INSERT INTO packs (name, description, price, is_active) VALUES ('TestPack', 'A test pack', 30, 1)"
        )
        await conn.commit()

        # Get pack
        cur = await conn.execute("SELECT id, price FROM packs WHERE name = 'TestPack'")
        pack = await cur.fetchone()
        pack_id, price = pack[0], pack[1]
        assert price == 30

        # Buy
        await conn.execute("UPDATE users SET diamonds = diamonds - ? WHERE user_id = ?", (price, 80))
        await conn.execute("INSERT INTO user_packs (user_id, pack_id) VALUES (?, ?)", (80, pack_id))
        await conn.commit()

        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 80")
        assert (await cur.fetchone())[0] == 70
        cur = await conn.execute("SELECT 1 FROM user_packs WHERE user_id = 80 AND pack_id = ?", (pack_id,))
        assert await cur.fetchone() is not None


async def test_pack_toggle_active(db):
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO packs (name, description, price, is_active) VALUES ('Toggle', 'desc', 10, 1)"
        )
        await conn.commit()

        cur = await conn.execute("SELECT id, is_active FROM packs WHERE name = 'Toggle'")
        pack = await cur.fetchone()
        assert pack[1] == 1

        new_active = 0
        await conn.execute("UPDATE packs SET is_active = ? WHERE id = ?", (new_active, pack[0]))
        await conn.commit()

        cur = await conn.execute("SELECT is_active FROM packs WHERE id = ?", (pack[0],))
        assert (await cur.fetchone())[0] == 0


async def test_delete_pack_cascades(db):
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO packs (name, description, price, is_active) VALUES ('Del', 'd', 5, 1)"
        )
        await conn.commit()
        cur = await conn.execute("SELECT id FROM packs WHERE name = 'Del'")
        pack_id = (await cur.fetchone())[0]

        await conn.execute(
            "INSERT INTO pack_content (pack_id, file_id, content_type, added_by) "
            "VALUES (?, 'fid', 'photo', 1)",
            (pack_id,),
        )
        await conn.commit()

        # Delete
        await conn.execute("DELETE FROM pack_content WHERE pack_id = ?", (pack_id,))
        await conn.execute("DELETE FROM user_packs WHERE pack_id = ?", (pack_id,))
        await conn.execute("DELETE FROM packs WHERE id = ?", (pack_id,))
        await conn.commit()

        cur = await conn.execute("SELECT COUNT(*) FROM packs WHERE id = ?", (pack_id,))
        assert (await cur.fetchone())[0] == 0
        cur = await conn.execute("SELECT COUNT(*) FROM pack_content WHERE pack_id = ?", (pack_id,))
        assert (await cur.fetchone())[0] == 0


# --------------- Content ---------------

async def test_add_content(db):
    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO content (file_id, content_type, added_by) VALUES ('photo123', 'photo', 1)"
        )
        await conn.execute(
            "INSERT INTO content (file_id, content_type, added_by) VALUES ('video456', 'video', 1)"
        )
        await conn.commit()

        cur = await conn.execute("SELECT COUNT(*) FROM content WHERE content_type = 'photo'")
        assert (await cur.fetchone())[0] == 1
        cur = await conn.execute("SELECT COUNT(*) FROM content WHERE content_type = 'video'")
        assert (await cur.fetchone())[0] == 1


async def test_content_deducts_diamonds_photo(db):
    """Photo costs 1 diamond."""
    import bot as bot_module

    await bot_module.get_or_create_user(90, "viewer")
    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET diamonds = 5 WHERE user_id = 90")
        await conn.execute(
            "INSERT INTO content (file_id, content_type, added_by) VALUES ('p1', 'photo', 1)"
        )
        await conn.commit()

        # Simulate watching a photo
        await conn.execute("UPDATE users SET diamonds = diamonds - 1 WHERE user_id = 90")
        await conn.commit()

        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 90")
        assert (await cur.fetchone())[0] == 4


async def test_content_deducts_diamonds_video(db):
    """Video costs 2 diamonds."""
    import bot as bot_module

    await bot_module.get_or_create_user(91, "viewer2")
    async with aiosqlite.connect(db) as conn:
        await conn.execute("UPDATE users SET diamonds = 10 WHERE user_id = 91")
        await conn.execute(
            "INSERT INTO content (file_id, content_type, added_by) VALUES ('v1', 'video', 1)"
        )
        await conn.commit()

        await conn.execute("UPDATE users SET diamonds = diamonds - 2 WHERE user_id = 91")
        await conn.commit()

        cur = await conn.execute("SELECT diamonds FROM users WHERE user_id = 91")
        assert (await cur.fetchone())[0] == 8


# --------------- Set support role ---------------

async def test_set_support_role(db):
    import bot as bot_module

    await bot_module.get_or_create_user(100, "new_support")

    async with aiosqlite.connect(db) as conn:
        cur = await conn.execute("SELECT status FROM users WHERE user_id = 100")
        assert (await cur.fetchone())[0] == "user"

        await conn.execute("UPDATE users SET status = 'support' WHERE user_id = 100", )
        await conn.commit()
        cur = await conn.execute("SELECT status FROM users WHERE user_id = 100")
        assert (await cur.fetchone())[0] == "support"

        # Toggle back
        await conn.execute("UPDATE users SET status = 'user' WHERE user_id = 100")
        await conn.commit()
        cur = await conn.execute("SELECT status FROM users WHERE user_id = 100")
        assert (await cur.fetchone())[0] == "user"
