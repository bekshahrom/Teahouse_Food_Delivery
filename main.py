from user import user_router
from admin import ADMIN_ID, admin_router
import storage
from aiogram.types import BotCommand
from aiogram import Bot, Dispatcher
import asyncio
import logging
import os

from dotenv import load_dotenv

load_dotenv(override=True)  # бояд пеш аз import-и admin бошад


TOKEN = os.getenv("BOT_TOKEN")


async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN муайян нашудааст!")
    if not ADMIN_ID:
        raise RuntimeError("ADMIN_ID муайян нашудааст!")

    storage.init_db()

    bot = Bot(token=TOKEN)
    dp = Dispatcher()

    dp.include_router(admin_router)
    dp.include_router(user_router)

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Оғоз"),
            BotCommand(command="menu", description="Менюи хурокҳо"),
            BotCommand(command="sabad", description="Сабади ман"),
            BotCommand(command="farmoishho", description="Фармоишҳои ман"),
            BotCommand(command="cancel", description="Бекор кардан"),
        ]
    )

    print("BOT STARTED")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
