"""The web process (§20): Telegram's updates, a health check, and the one Sender, which also drains the outbox the
worker fills. The updates come by webhook when COACH_WEBHOOK_URL and COACH_WEBHOOK_SECRET are both set, and by long
polling when neither is.

By webhook, an update is handled to the end before Telegram gets its answer: 200 when it was handled or failed in a
way a retry would not mend, 500 when the database could not be reached, so Telegram delivers it again. The webhook is
set at start-up and left set at shutdown.

By long polling, the process asks Telegram for its updates as ``coach.bot.poll`` does, and ``POST /telegram`` does not
exist. An update once fetched is not delivered again. Should the polling end by itself, the bot would hear nothing while
the process looks alive: ``/health`` then answers 503 and the process stops, so that Docker starts it again.

The phone app's interface (``coach.api``) stands under /v1 while COACH_APP_LIMIT is set, on the same database; without
the setting there is no such path. The page on people's data, /privacy, is there while COACH_CONTACT is set.

Run with ``PYTHONPATH=src python -m coach.web.app``; the settings come from the environment over ``.env``."""

import asyncio
import logging
import os
import secrets
import signal
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import psycopg
import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.types import Update
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from coach.api import privacy
from coach.api.app import World
from coach.api.app import build as build_api
from coach.bot import asking
from coach.bot.app import ALLOWED_UPDATES, Deps, bot_username, build_dispatcher, set_commands, system_seed
from coach.bot.sender import Sender
from coach.bot.session import telegram_session
from coach.settings import Settings, SettingsError, read_env_file
from coach.store import outbox
from coach.store.content import ContentCache
from coach.store.db import open_pool
from coach.store.server_errors import ROOT, ServerErrors

log = logging.getLogger(__name__)

DRAIN_EVERY_SECONDS = 1.0  # between two passes of the outbox while rows go out
DRAIN_IDLE_SECONDS = 5.0  # after a pass that sent nothing: what the worker queues may wait that long
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"

# Shutdown, in seconds. Docker kills the process 10 seconds after it asked it to stop. In turn: uvicorn waits for the
# requests in hand (the updates, by webhook; the health check alone, by long polling; and those of the phone app while its
# interface is on), long polling ends, the answers to learners' questions end (``coach.bot.asking``: 3.5, only while they
# are on), the drain stops, the bot's session (0.25) and the pool close. At the very most about 6.9 seconds by webhook and
# 8.6 by long polling with the questions on, 6.4 and 8.1 with them off. The interface adds nothing by webhook and one
# second by long polling: 9.6, and 9.1 with the questions off.
HEALTH_REQUESTS_SHUTDOWN_SECONDS = 1
APP_REQUESTS_SHUTDOWN_SECONDS = 2  # by long polling with the interface on, whose requests need their time too
UPDATES_SHUTDOWN_SECONDS = 5  # how long shutdown waits for the updates in hand, by webhook and by long polling
UPDATES_SHUTDOWN_ASK_SECONDS = 2  # the same while learners' questions are on, whose answers need their time too
POLLING_END_SECONDS = 0.75  # and for the polling itself to end beyond that
DRAIN_SHUTDOWN_SECONDS = 0.5
POOL_SHUTDOWN_SECONDS = 0.5
# The last errors are written while the bot's session closes, within its 0.25 seconds, so this adds nothing to the total.
ERRORS_SHUTDOWN_SECONDS = 0.25


class _Webhook(NamedTuple):
    url: str
    secret: str


def create_app(
    settings: Settings,
    *,
    session: BaseSession | None = None,
    clock: Callable[[], datetime] | None = None,
    stop_process: Callable[[], None] | None = None,
) -> FastAPI:
    """The app; it connects to the database and Telegram only at start-up. A webhook URL without its secret, or a
    secret without its URL: SettingsError. ``stop_process`` ends the process when the long polling ends by itself; by
    default it sends this process SIGTERM, on which uvicorn shuts the app down and exits."""
    webhook = _webhook(settings)
    mode = "webhook" if webhook else "polling"
    now = clock or (lambda: datetime.now(UTC))
    stop = stop_process or _terminate

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await open_pool(settings.database_url)
        bot = Bot(
            settings.bot_token,
            session=telegram_session(session),
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        # The errors logged become events (coach.store.server_errors), uvicorn's too, whose logger does not propagate.
        errors = ServerErrors(pool, loggers=(ROOT, "uvicorn"))
        try:
            errors.start()
            deps = Deps(
                pool=pool,
                contents=ContentCache(names_hidden=settings.hide_game_names == "all"),
                sender=Sender(pool, clock=now, audio_url=settings.audio_url),
                clock=now,
                settings=settings,
                bot_username=await bot_username(bot),
                seeds=system_seed,
            )
            dp = build_dispatcher(deps)
            if webhook:
                await bot.set_webhook(
                    webhook.url,
                    secret_token=webhook.secret,
                    allowed_updates=ALLOWED_UPDATES,
                    drop_pending_updates=False,
                )
            else:  # Telegram refuses getUpdates while a webhook is set; the updates waiting stay (coach.bot.poll)
                await bot.delete_webhook(drop_pending_updates=False)
            await set_commands(bot)
            log.info("Telegram's updates come by %s", "webhook" if webhook else "long polling")
            shutting_down = False

            async def drain_step() -> int:
                return await outbox.drain_once(pool, bot, deps.sender, now())

            async def drain_forever() -> None:
                # the module values, read on every turn
                await outbox.drain_forever(drain_step, lambda: (DRAIN_EVERY_SECONDS, DRAIN_IDLE_SECONDS))

            deps.ask = asking.open_desk(settings, pool, deps.contents, deps.sender, now)
            updates_wait = _updates_wait(asking=deps.ask is not None)

            async def poll() -> None:
                try:  # uvicorn owns the signals, and the lifespan closes the bot's session
                    await dp.start_polling(
                        bot,
                        allowed_updates=ALLOWED_UPDATES,
                        handle_signals=False,
                        close_bot_session=False,
                        tasks_shutdown_timeout=updates_wait,
                    )
                except Exception:
                    log.exception("long polling failed")
                if not shutting_down:
                    log.error(
                        "long polling has ended: the bot hears nothing, so the process stops for Docker to restart"
                    )
                    app.state.deaf = True
                    stop()

            app.state.bot, app.state.dp, app.state.deps, app.state.drain_step = bot, dp, deps, drain_step
            app.state.deaf = False
            app.state.drain_task = asyncio.create_task(drain_forever())
            app.state.polling_task = None if webhook else asyncio.create_task(poll())
            try:
                yield
            finally:
                shutting_down = True
                if app.state.polling_task is not None:
                    await _stop_polling(dp, app.state.polling_task, updates_wait)
                if deps.ask is not None:  # no update comes any more: the answers in hand are given or given up
                    await deps.ask.aclose()
                app.state.drain_task.cancel()
                await asyncio.wait({app.state.drain_task}, timeout=DRAIN_SHUTDOWN_SECONDS)
        finally:
            errors_stop = asyncio.create_task(errors.stop(ERRORS_SHUTDOWN_SECONDS))
            await bot.session.close()  # a webhook stays set (§20)
            await errors_stop
            await pool.close(timeout=POOL_SHUTDOWN_SECONDS)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    if webhook:  # without one there is no secret to check, so nothing that reaches the port may hand the bot an update
        secret = webhook.secret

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
        if request.app.state.deaf:
            return JSONResponse({"ok": False, "mode": mode}, status_code=503)
        deps: Deps = request.app.state.deps
        try:
            async with deps.pool.connection() as conn:
                row = await (await conn.execute("select version from coach.content_meta")).fetchone()
        except psycopg.Error as exc:
            log.warning("health check: the database is unavailable (%s)", type(exc).__name__)
            return JSONResponse({"ok": False, "mode": mode}, status_code=503)
        assert row is not None
        return JSONResponse({"ok": True, "content_version": row["version"], "mode": mode})

    if settings.app_limit is not None:
        limit = settings.app_limit

        def world() -> World:
            deps: Deps = app.state.deps
            return World(
                pool=deps.pool,
                contents=deps.contents.hiding_names() if settings.hide_game_names else deps.contents,
                clock=deps.clock,
                limit=limit,
                min_version=settings.app_min_version,
                bot=f"https://t.me/{deps.bot_username}?start=app",
                audio_url=lambda request: settings.audio_url,
            )

        app.mount("/v1", build_api(world))

    if settings.contact is not None:
        app.add_route(privacy.PATH, privacy.endpoint(settings.contact), methods=["GET"])

    return app


def _webhook(settings: Settings) -> _Webhook | None:
    """The webhook when both its settings are given, None (long polling) when neither is. One without the other is a
    configuration half written, never quietly taken for long polling: SettingsError naming the one missing."""
    url, secret = settings.webhook_url, settings.webhook_secret
    if url and secret:
        return _Webhook(url, secret)
    if url or secret:
        missing, given = (
            ("COACH_WEBHOOK_SECRET", "COACH_WEBHOOK_URL") if url else ("COACH_WEBHOOK_URL", "COACH_WEBHOOK_SECRET")
        )
        raise SettingsError(f"{missing} is not set but {given} is: a webhook needs both, long polling neither")
    return None


def _requests_wait(settings: Settings) -> int:
    """How long uvicorn waits at shutdown for the requests in hand."""
    if _webhook(settings):
        return _updates_wait(asking=asking.desk_off(settings) is None)
    return HEALTH_REQUESTS_SHUTDOWN_SECONDS if settings.app_limit is None else APP_REQUESTS_SHUTDOWN_SECONDS


def _updates_wait(*, asking: bool) -> int:
    """How long shutdown waits for the updates in hand, given whether learners' questions are on."""
    return UPDATES_SHUTDOWN_ASK_SECONDS if asking else UPDATES_SHUTDOWN_SECONDS


async def _stop_polling(dp: Dispatcher, task: asyncio.Task[None], updates_wait: float) -> None:
    """Ends the polling and waits for it, no longer than its share of the shutdown. Cancelling start_polling would
    leave aiogram's own tasks running, so aiogram is asked to stop; a task whose polling has not started yet, or has ended already, is cancelled instead."""
    ends = asyncio.get_running_loop().time() + updates_wait + POLLING_END_SECONDS
    try:
        async with asyncio.timeout_at(ends - POLLING_END_SECONDS / 3):
            await dp.stop_polling()
    except (RuntimeError, TimeoutError):  # aiogram: polling is not started; or a handler does not stop
        task.cancel()
    await asyncio.wait({task}, timeout=max(0.0, ends - asyncio.get_running_loop().time()))


def _terminate() -> None:
    os.kill(os.getpid(), signal.SIGTERM)  # uvicorn shuts the app down and exits; Docker starts the container again


def serve(settings: Settings, port: int) -> None:
    """Runs the app until the process is asked to stop. uvicorn by itself would wait for the requests in hand without
    end."""
    uvicorn.run(create_app(settings), host="0.0.0.0", port=port, timeout_graceful_shutdown=_requests_wait(settings))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    env = {**env_file, **os.environ}
    serve(Settings.from_env(env), int(env.get("PORT", "8080")))
