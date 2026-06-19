"""Tests for keyboard / menu builder functions."""

import aiosqlite
import pytest
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def test_cancel_keyboard_returns_inline_markup():
    import bot as bot_module

    kb = bot_module.cancel_keyboard()
    assert isinstance(kb, InlineKeyboardMarkup)
    assert len(kb.inline_keyboard) == 1
    assert kb.inline_keyboard[0][0].callback_data == "cancel_fsm"


def test_owner_menu_has_expected_buttons():
    import bot as bot_module

    kb = bot_module.owner_menu()
    assert isinstance(kb, InlineKeyboardMarkup)
    all_cb = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "admin_packs" in all_cb
    assert "admin_add_content" in all_cb
    assert "admin_broadcast" in all_cb
    assert "admin_ban" in all_cb
    assert "admin_tickets" in all_cb
    assert "admin_give_diamonds" in all_cb
    assert "admin_mass_give" in all_cb
    assert "admin_all_users" in all_cb
    assert "admin_create_promo" in all_cb
    assert "admin_logs" in all_cb
    assert "admin_set_support" in all_cb
    assert "bulk_upload_start" in all_cb
    assert "main_menu" in all_cb


def test_support_menu_has_expected_buttons():
    import bot as bot_module

    kb = bot_module.support_menu()
    assert isinstance(kb, InlineKeyboardMarkup)
    all_cb = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "support_tickets" in all_cb
    assert "support_write_channel" in all_cb
    assert "support_stats" in all_cb
    assert "admin_logs" in all_cb
    assert "main_menu" in all_cb


async def test_main_menu_regular_user(db):
    import bot as bot_module

    await bot_module.get_or_create_user(1, "user1")
    kb = await bot_module.main_menu(1)
    assert isinstance(kb, InlineKeyboardMarkup)
    all_cb = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "watch_photo" in all_cb
    assert "watch_video" in all_cb
    assert "daily_bonus" in all_cb
    assert "profile" in all_cb
    assert "shop" in all_cb
    assert "support" in all_cb
    # Regular user should not see owner or support panel
    assert "owner_menu" not in all_cb
    assert "support_menu" not in all_cb


async def test_main_menu_owner_sees_owner_panel(db):
    import bot as bot_module

    await bot_module.get_or_create_user(bot_module.OWNER_ID, "owner")
    kb = await bot_module.main_menu(bot_module.OWNER_ID)
    all_cb = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "owner_menu" in all_cb


async def test_main_menu_support_user_sees_support_panel(db):
    import bot as bot_module

    async with aiosqlite.connect(db) as conn:
        await conn.execute(
            "INSERT INTO users (user_id, username, status, internal_id) "
            "VALUES (555, 'sup', 'support', 'SUP00555')"
        )
        await conn.commit()

    kb = await bot_module.main_menu(555)
    all_cb = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "support_menu" in all_cb
    assert "owner_menu" not in all_cb
