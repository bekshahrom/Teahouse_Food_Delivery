import logging
import os
import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

import storage
from admin import notify_admin

user_router = Router()

MAX_QTY = 20
PHONE_RE = re.compile(r"^\+?\d{9,15}$")


class OrderState(StatesGroup):
    phone = State()
    address = State()
    payment = State()
    confirming = State()


# ---------- Ёрирасонҳо ----------

def load_cart_items(cart: dict) -> list[dict]:
    """Аз сабад рӯйхати хурокҳоро бо нархи ҳозира месозад (хуроки нестшударо намегирад)."""
    items = []
    for key, qty in cart.items():
        item = storage.get_item(int(key))
        if item and qty > 0:
            items.append({**item, "qty": qty})
    return items


def cart_total(items: list[dict]) -> int:
    return sum(i["price"] * i["qty"] for i in items)


def cart_text(items: list[dict]) -> str:
    lines = ["🛒 Сабади шумо:", ""]
    for i in items:
        lines.append(f"• {i['name']} × {i['qty']} = {i['price'] * i['qty']} сомонӣ")
    lines.append(f"\n💰 Ҷамъ: {cart_total(items)} сомонӣ")
    return "\n".join(lines)


def cart_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for i in items:
        rows.append(
            [
                InlineKeyboardButton(text="➖", callback_data=f"dec:{i['id']}"),
                InlineKeyboardButton(text=f"{i['name']} × {i['qty']}", callback_data="noop"),
                InlineKeyboardButton(text="➕", callback_data=f"inc:{i['id']}"),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="🗑 Тоза кардан", callback_data="clear"),
            InlineKeyboardButton(text="🍽 Ба меню", callback_data="back_menu"),
        ]
    )
    rows.append([InlineKeyboardButton(text="✅ Фармоиш додан", callback_data="checkout")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def render_cart(message: Message, cart: dict, edit: bool = False) -> None:
    items = load_cart_items(cart)
    if items:
        text, kb = cart_text(items), cart_keyboard(items)
    else:
        text, kb = "🛒 Сабад холӣ аст. Барои дидани меню /menu равон кунед.", None

    if edit:
        try:
            await message.edit_text(text, reply_markup=kb)
        except TelegramBadRequest:
            pass  # "message is not modified"
    else:
        await message.answer(text, reply_markup=kb)


def summary_text(items: list[dict], data: dict) -> str:
    lines = ["Фармоиши шумо:", ""]
    for i in items:
        lines.append(f"• {i['name']} × {i['qty']} = {i['price'] * i['qty']} сомонӣ")
    lines.append(f"\n💰 Ҷамъ: {cart_total(items)} сомонӣ")
    lines.append(f"📞 {data.get('phone')}")
    lines.append(f"📍 {data.get('address')}")
    lines.append(storage.PAYMENT_LABELS.get(data.get("payment"), "-"))
    lines.append("\nТасдиқ мекунед?")
    return "\n".join(lines)


async def send_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(None)  # сабад нигоҳ дошта мешавад, танҳо ҳолат тоза мешавад
    items = storage.get_menu()
    if not items:
        await message.answer("Меню ҳоло холӣ аст...")
        return

    buttons = [
        [
            InlineKeyboardButton(
                text=f"{item['name']} - {item['price']} сомонӣ",
                callback_data=f"add:{item['id']}",
            )
        ]
        for item in items
    ]
    buttons.append([InlineKeyboardButton(text="🛒 Сабадро дидан", callback_data="cart")])
    await message.answer(
        "Хурокро интихоб кунед (ҳар пахш = +1 порция):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


# ---------- Фармонҳо (бояд пеш аз ҳолатҳо бошанд) ----------

@user_router.message(Command("start"))
async def start(message: Message):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🍽 Менюро дидан", callback_data="show_menu")]
        ]
    )
    text = (
        "👋 Хуш омадед ба боти доставка!\n\n"
        "🍽 Менюро бинед, хурокҳоро ба сабад илова кунед.\n"
        "🚚 Мо зуд меорем!"
    )
    if os.path.exists("welcome.jpg"):
        await message.answer_photo(FSInputFile("welcome.jpg"), caption=text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)


@user_router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Бекор карда шуд. Барои оғози нав /menu равон кунед.",
        reply_markup=ReplyKeyboardRemove(),
    )


@user_router.message(Command("menu"))
async def menu(message: Message, state: FSMContext):
    await send_menu(message, state)


@user_router.message(Command("sabad"))
async def cart_command(message: Message, state: FSMContext):
    await state.set_state(None)
    data = await state.get_data()
    await render_cart(message, data.get("cart", {}))


@user_router.message(Command("farmoishho"))
async def my_orders(message: Message):
    orders = storage.get_user_orders(message.from_user.id, limit=5)
    if not orders:
        await message.answer("Шумо ҳоло фармоиш надоред. Барои оғоз /menu равон кунед.")
        return

    lines = ["📋 Фармоишҳои охирини шумо:", ""]
    for o in orders:
        when = o["created_at"][:16].replace("T", " ")
        status = storage.STATUS_LABELS.get(o["status"], o["status"])
        lines.append(f"№{o['id']} · {when} · {o['total']} сомонӣ · {status}")
    await message.answer("\n".join(lines))


# ---------- Меню ва сабад (тугмаҳо) ----------

@user_router.callback_query(F.data == "show_menu")
async def show_menu_button(callback: CallbackQuery, state: FSMContext):
    await send_menu(callback.message, state)
    await callback.answer()


@user_router.callback_query(F.data == "back_menu")
async def back_to_menu(callback: CallbackQuery, state: FSMContext):
    await send_menu(callback.message, state)
    await callback.answer()


@user_router.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(F.data.startswith("add:"))
async def add_to_cart(callback: CallbackQuery, state: FSMContext):
    item = storage.get_item(int(callback.data.split(":")[1]))
    if not item:
        await callback.answer("Ин хурок дигар дар меню нест", show_alert=True)
        return

    await state.set_state(None)
    data = await state.get_data()
    cart = dict(data.get("cart", {}))
    key = str(item["id"])
    cart[key] = min(cart.get(key, 0) + 1, MAX_QTY)
    await state.update_data(cart=cart)
    await callback.answer(f"✅ {item['name']} × {cart[key]}")


@user_router.callback_query(F.data == "cart")
async def cart_button(callback: CallbackQuery, state: FSMContext):
    await state.set_state(None)
    data = await state.get_data()
    await render_cart(callback.message, data.get("cart", {}))
    await callback.answer()


@user_router.callback_query(F.data.startswith(("inc:", "dec:")))
async def change_qty(callback: CallbackQuery, state: FSMContext):
    action, item_id = callback.data.split(":")
    await state.set_state(None)
    data = await state.get_data()
    cart = dict(data.get("cart", {}))

    qty = cart.get(item_id, 0) + (1 if action == "inc" else -1)
    qty = min(qty, MAX_QTY)
    if qty <= 0:
        cart.pop(item_id, None)
    else:
        cart[item_id] = qty

    await state.update_data(cart=cart)
    await render_cart(callback.message, cart, edit=True)
    await callback.answer()


@user_router.callback_query(F.data == "clear")
async def clear_cart(callback: CallbackQuery, state: FSMContext):
    await state.set_state(None)
    await state.update_data(cart={})
    await render_cart(callback.message, {}, edit=True)
    await callback.answer("Сабад тоза шуд")


# ---------- Фармоиш додан: телефон -> суроға -> пардохт -> тасдиқ ----------

@user_router.callback_query(F.data == "checkout")
async def checkout(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not load_cart_items(data.get("cart", {})):
        await callback.answer("Сабад холӣ аст", show_alert=True)
        return

    await state.set_state(OrderState.phone)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📞 Рақамро фиристед", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await callback.message.answer(
        "Рақами телефони худро фиристед (тугмаро пахш кунед ё нависед).\n"
        "Масалан: +992901234567\n"
        "Бекор кардан: /cancel",
        reply_markup=kb,
    )
    await callback.answer()


@user_router.message(OrderState.phone)
async def get_phone(message: Message, state: FSMContext):
    if message.contact:
        phone = message.contact.phone_number
    else:
        phone = (message.text or "").replace(" ", "").replace("-", "")

    if not PHONE_RE.match(phone):
        await message.answer("Рақам нодуруст аст. Масалан: +992901234567\nБекор кардан: /cancel")
        return

    await state.update_data(phone=phone)
    await state.set_state(OrderState.address)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📍 Ҷойгиршавиро фиристед", request_location=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await message.answer(
        "Суроғаи доставкаро нависед ё ҷойгиршавиро фиристед.\nБекор кардан: /cancel",
        reply_markup=kb,
    )


@user_router.message(OrderState.address)
async def get_address(message: Message, state: FSMContext):
    if message.location:
        await state.update_data(
            address="📍 Ҷойгиршавӣ аз харита",
            lat=message.location.latitude,
            lon=message.location.longitude,
        )
    elif message.text and len(message.text.strip()) >= 5:
        await state.update_data(address=message.text.strip(), lat=None, lon=None)
    else:
        await message.answer("Суроғаро нависед (камаш 5 ҳарф) ё ҷойгиршавиро фиристед.")
        return

    await state.set_state(OrderState.payment)
    await message.answer("Суроға қабул шуд ✅", reply_markup=ReplyKeyboardRemove())

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=storage.PAYMENT_LABELS["cash"], callback_data="pay:cash"),
                InlineKeyboardButton(text=storage.PAYMENT_LABELS["card"], callback_data="pay:card"),
            ]
        ]
    )
    await message.answer("Усули пардохтро интихоб кунед:", reply_markup=kb)


@user_router.callback_query(OrderState.payment, F.data.startswith("pay:"))
async def choose_payment(callback: CallbackQuery, state: FSMContext):
    method = callback.data.split(":")[1]
    if method not in storage.PAYMENT_LABELS:
        await callback.answer("Усули нодуруст", show_alert=True)
        return

    await state.update_data(payment=method)
    data = await state.get_data()
    items = load_cart_items(data.get("cart", {}))
    if not items:
        await state.clear()
        await callback.message.edit_text("Сабад холӣ шуд. Барои оғози нав /menu равон кунед.")
        await callback.answer()
        return

    await state.set_state(OrderState.confirming)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Тасдиқ", callback_data="cfm:yes"),
                InlineKeyboardButton(text="❌ Бекор", callback_data="cfm:no"),
            ]
        ]
    )
    await callback.message.edit_text(summary_text(items, data), reply_markup=kb)
    await callback.answer()


@user_router.callback_query(OrderState.confirming, F.data == "cfm:yes")
async def confirm(callback: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    items = load_cart_items(data.get("cart", {}))
    if not items:
        await state.clear()
        await callback.message.edit_text("Сабад холӣ шуд. Барои оғози нав /menu равон кунед.")
        await callback.answer()
        return

    order_id = storage.create_order(
        user_id=callback.from_user.id,
        user_name=callback.from_user.full_name,
        items=[{"name": i["name"], "price": i["price"], "qty": i["qty"]} for i in items],
        phone=data.get("phone"),
        address=data.get("address"),
        payment=data.get("payment"),
        lat=data.get("lat"),
        lon=data.get("lon"),
    )
    await state.clear()
    await callback.message.edit_text(
        f"Фармоиши №{order_id} фиристода шуд ✅\n"
        "Баъди қабули админ ба шумо хабар медиҳем.\n"
        "Ҳолати фармоишҳо: /farmoishho"
    )
    await callback.answer()

    try:
        await notify_admin(bot, order_id)
    except TelegramAPIError:
        logging.exception("Ба админ паём фиристода нашуд (фармоиш №%s)", order_id)


@user_router.callback_query(OrderState.confirming, F.data == "cfm:no")
async def decline(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Фармоиш бекор карда шуд.")
    await callback.answer()
