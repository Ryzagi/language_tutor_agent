"""The web process (§20): Telegram's webhook, a health check, and the one Sender, which also drains the outbox the
worker fills. An update is handled to the end before Telegram gets its answer: 200 when it was handled or failed in a
way a retry would not mend, 500 when the database could not be reached, so Telegram delivers it again. The webhook is
set at start-up and left set at shutdown.

Run with ``PYTHONPATH=src python -m coach.web.app``; the settings come from the environment over ``.env``."""

import asyncio
import contextlib
import logging
import os
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import uvicorn
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.types import Update
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from coach.bot.app import Deps, build_dispatcher, set_commands
from coach.bot.sender import Sender
from coach.settings import Settings, SettingsError, read_env_file
from coach.store import outbox
from coach.store.content import ContentCache
from coach.store.db import open_pool

log = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]
DRAIN_EVERY_SECONDS = 1.0
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def create_app(
    settings: Settings, *, session: BaseSession | None = None, clock: Callable[[], datetime] | None = None
) -> FastAPI:
    """The app; it connects to the database and Telegram only at start-up. Without a webhook URL and secret:
    SettingsError."""
    if not settings.webhook_url or not settings.webhook_secret:
        raise SettingsError("the web process needs COACH_WEBHOOK_URL and COACH_WEBHOOK_SECRET")
    url, secret = settings.webhook_url, settings.webhook_secret
    now = clock or (lambda: datetime.now(UTC))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await open_pool(settings.database_url)
        bot = Bot(settings.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        try:
            deps = Deps(
                pool=pool, contents=ContentCache(), sender=Sender(pool, clock=now), clock=now, settings=settings
            )
            dp = build_dispatcher(deps)
            await bot.set_webhook(url, secret_token=secret, allowed_updates=ALLOWED_UPDATES, drop_pending_updates=False)
            await set_commands(bot)

            async def drain_step() -> int:
                return await outbox.drain_once(pool, bot, deps.sender, now())

            async def drain_forever() -> None:
                while True:
                    await asyncio.sleep(DRAIN_EVERY_SECONDS)  # the module value, read on every turn
                    try:
                        await drain_step()
                    except Exception:
                        log.exception("outbox drain failed")

            app.state.bot, app.state.dp, app.state.deps, app.state.drain_step = bot, dp, deps, drain_step
            app.state.drain_task = asyncio.create_task(drain_forever())
            try:
                yield
            finally:
                app.state.drain_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await app.state.drain_task
        finally:
            await bot.session.close()  # the webhook stays set (§20)
            await pool.close()

    app = FastAPI(lifespan=lifespan)

    @app.post("/telegram")
    async def telegram(request: Request) -> Response:
        got = request.headers.get(SECRET_HEADER, "").encode()
        if not secrets.compare_digest(got, secret.encode()):
            return Response(status_code=401)
        state = request.app.state
        try:
            update = Update.model_validate(await request.json(), context={"bot": state.bot})
            await state.dp.feed_update(state.bot, update)  # finished before Telegram gets its answer (§20)
        except psycopg.OperationalError:
            log.exception("database unavailable: 500, so Telegram redelivers")
            return Response(status_code=500)
        except Exception:
            log.exception("update failed: 200, so Telegram does not redeliver it")
        return Response(status_code=200)

    @app.get("/health")
    async def health(request: Request) -> Response:
        deps: Deps = request.app.state.deps
        try:
            async with deps.pool.connection() as conn:
                row = await (await conn.execute("select version from coach.content_meta")).fetchone()
        except psycopg.Error as exc:
            log.warning("health check: the database is unavailable (%s)", type(exc).__name__)
            return JSONResponse({"ok": False}, status_code=503)
        assert row is not None
        return JSONResponse({"ok": True, "content_version": row["version"]})

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    env = {**env_file, **os.environ}
    uvicorn.run(create_app(Settings.from_env(env)), host="0.0.0.0", port=int(env.get("PORT", "8080")))
