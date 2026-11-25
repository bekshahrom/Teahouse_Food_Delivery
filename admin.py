import os

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

import storage
from storage import STATUS_LABELS

from dotenv import load_dotenv

load_dotenv(override=True)
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

admin_router = Router()
# Як фильтр барои тамоми роутер: танҳо админ
admin_router.message.filter(F.from_user.id == ADMIN_ID)
admin_router.callback_query.filter(F.from_user.id == ADMIN_ID)


class EditItem(StatesGroup):
    waiting = State()


# action -> (аз кадом ҳолатҳо иҷозат аст, ҳолати нав)
ORDER_ACTIONS = {
    "ok": ({"new"}, "accepted"),
    "go": ({"accepted"}, "delivering"),
    "done": ({"delivering"}, "done"),
    "no": ({"new", "accepted"}, "cancelled"),
}

# Паём ба муштарӣ ҳангоми тағйири ҳолат
CUSTOMER_TEXT = {
    "accepted": "Фармоиши №{id} қабул шуд ва тайёр мешавад 🍳",
    "delivering": "Фармоиши №{id} дар роҳ аст 🚚",
    "done": "Фармоиши №{id} расонида шуд. Нӯшу ҷон! 🍽",
    "cancelled": "Мутаассифона, фармоиши №{id} бекор карда шуд ❌",
}


# ---------- Ёрирасонҳо ----------

def parse_name_price(text: str):
    """'Палав бо гӯшт 25' -> ('Палав бо гӯшт', 25) ё None."""
    parts = text.strip().rsplit(" ", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        return None
    name = parts[0].strip()
    if not name:
        return None
    return name, int(parts[1])


def menu_text(menu: list[dict]) -> str:
    if not menu:
        return "Меню холӣ аст"
    return "\n".join(f"{i['id']}. {i['name']} - {i['price']} сомонӣ" for i in menu)


def menu_keyboard(menu: list[dict]) -> InlineKeyboardMarkup | None:
    if not menu:
        return None
    rows = [
        [
            InlineKeyboardButton(
                text=f"✏️ {i['name']}", callback_data=f"edit:{i['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"del:{i['id']}"),
        ]
        for i in menu
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def refresh_menu_message(message: Message) -> None:
    menu = storage.get_menu()
    try:
        await message.edit_text(menu_text(menu), reply_markup=menu_keyboard(menu))
    except TelegramBadRequest:
        pass  # "message is not modified"


def order_text(order: dict) -> str:
    lines = [
        f"📦 Фармоиши №{order['id']}",
        f"👤 {order['user_name']} (ID: {order['user_id']})",
    ]
    if order.get("phone"):
        lines.append(f"📞 {order['phone']}")
    if order.get("address"):
        lines.append(f"📍 {order['address']}")
    if order.get("lat") is not None and order.get("lon") is not None:
        lines.append(
            f"🗺 https://maps.google.com/?q={order['lat']},{order['lon']}")
    if order.get("payment"):
        lines.append(storage.PAYMENT_LABELS.get(
            order["payment"], order["payment"]))
    lines.append("")
    for i in order["items"]:
        lines.append(
            f"• {i['name']} × {i['qty']} = {i['price'] * i['qty']} сомонӣ")
    lines.append(f"\n💰 Ҷамъ: {order['total']} сомонӣ")
    lines.append(
        f"Ҳолат: {STATUS_LABELS.get(order['status'], order['status'])}")
    return "\n".join(lines)


def order_keyboard(order_id: int, status: str) -> InlineKeyboardMarkup | None:
    """Тугмаҳо вобаста ба ҳолати фармоиш."""
    if status == "new":
        row = [
            InlineKeyboardButton(
                text="✅ Қабул", callback_data=f"ord:{order_id}:ok"),
            InlineKeyboardButton(
                text="❌ Бекор", callback_data=f"ord:{order_id}:no"),
        ]
    elif status == "accepted":
        row = [
            InlineKeyboardButton(
                text="🚚 Дар роҳ", callback_data=f"ord:{order_id}:go"),
            InlineKeyboardButton(
                text="❌ Бекор", callback_data=f"ord:{order_id}:no"),
        ]
    elif status == "delivering":
        row = [
            InlineKeyboardButton(text="✅ Расонида шуд",
                                 callback_data=f"ord:{order_id}:done"),
        ]
    else:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def render_order(message: Message, order: dict) -> None:
    try:
        await message.edit_text(
            order_text(order),
            reply_markup=order_keyboard(order["id"], order["status"]),
        )
    except TelegramBadRequest:
        pass


async def notify_admin(bot: Bot, order_id: int) -> None:
    """Аз user.py баъди сохтани фармоиш даъват мешавад."""
    order = storage.get_order(order_id)
    if not order:
        return
    await bot.send_message(
        ADMIN_ID,
        order_text(order),
        reply_markup=order_keyboard(order_id, order["status"]),
    )
    if order.get("lat") is not None and order.get("lon") is not None:
        try:
            await bot.send_location(ADMIN_ID, order["lat"], order["lon"])
        except TelegramAPIError:
            pass


# ---------- Фармонҳо ----------

@admin_router.message(Command("ilova"))
async def ilova(message: Message, command: CommandObject):
    parsed = parse_name_price(command.args or "")
    if not parsed:
        await message.answer("Истифода: /ilova <ном> <нарх>\nМасалан: /ilova Палав 25")
        return

    name, price = parsed
    item_id = storage.add_item(name, price)
    if item_id is None:
        await message.answer(f"«{name}» аллакай дар меню ҳаст")
        return
    await message.answer(f"Илова шуд: №{item_id} {name} - {price} сомонӣ")


@admin_router.message(Command("gum"))
async def gum(message: Message, command: CommandObject):
    arg = (command.args or "").strip()
    if not arg.isdigit():
        await message.answer("Истифода: /gum <id>\nМасалан: /gum 3\nId-ҳоро дар /admin_menu бинед")
        return

    item = storage.get_item(int(arg))
    if not item or not storage.delete_item(item["id"]):
        await message.answer(f"Хуроки №{arg} ёфт нашуд")
        return
    await message.answer(f"«{item['name']}» нест карда шуд")


@admin_router.message(Command("admin_menu"))
async def show_menu(message: Message):
    menu = storage.get_menu()
    await message.answer(menu_text(menu), reply_markup=menu_keyboard(menu))


@admin_router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Бекор карда шуд")


# ---------- Тугмаҳои меню ----------

@admin_router.callback_query(F.data.startswith("del:"))
async def cb_delete(call: CallbackQuery):
    item_id = int(call.data.split(":")[1])
    ok = storage.delete_item(item_id)
    await call.answer("Нест карда шуд 🗑" if ok else "Ёфт нашуд")
    await refresh_menu_message(call.message)


@admin_router.callback_query(F.data.startswith("edit:"))
async def cb_edit(call: CallbackQuery, state: FSMContext):
    item_id = int(call.data.split(":")[1])
    item = storage.get_item(item_id)
    if not item:
        await call.answer("Ёфт нашуд", show_alert=True)
        return

    await state.set_state(EditItem.waiting)
    await state.update_data(item_id=item_id)
    await call.message.answer(
        f"«{item['name']}» ({item['price']} сомонӣ) тағйир мекунем.\n"
        "Ном ва нархи навро нависед, масалан: Палав 30\n"
        "Бекор кардан: /cancel"
    )
    await call.answer()


@admin_router.message(EditItem.waiting, F.text, ~F.text.startswith("/"))
async def edit_item_value(message: Message, state: FSMContext):
    parsed = parse_name_price(message.text)
    if not parsed:
        await message.answer("Формат нодуруст. Масалан: Палав 30\nБекор кардан: /cancel")
        return

    data = await state.get_data()
    name, price = parsed
    if storage.update_item(data["item_id"], name, price):
        await message.answer(f"Тағйир ёфт: {name} - {price} сомонӣ ✅")
    else:
        await message.answer("Хурок ёфт нашуд ё чунин ном аллакай ҳаст")
    await state.clear()


# ---------- Тугмаҳои фармоиш ----------

@admin_router.callback_query(F.data.startswith("ord:"))
async def cb_order(call: CallbackQuery, bot: Bot):
    _, order_id, action = call.data.split(":")
    order_id = int(order_id)
    order = storage.get_order(order_id)
    if not order:
        await call.answer("Фармоиш ёфт нашуд", show_alert=True)
        return

    rule = ORDER_ACTIONS.get(action)
    if not rule:
        await call.answer("Амали номаълум", show_alert=True)
        return

    allowed_from, new_status = rule
    if order["status"] not in allowed_from:
        # Масалан, дубора пахш шуд: паёмро ба ҳолати воқеӣ меорем
        await call.answer("Ин қадам аллакай иҷро шудааст", show_alert=True)
        await render_order(call.message, order)
        return

    storage.set_order_status(order_id, new_status)
    order["status"] = new_status
    await render_order(call.message, order)
    await call.answer(STATUS_LABELS[new_status])

    # Ба муштарӣ хабар медиҳем
    try:
        await bot.send_message(
            order["user_id"], CUSTOMER_TEXT[new_status].format(id=order_id)
        )
    except TelegramAPIError:
        pass  # муштарӣ бот-ро баста бошад
