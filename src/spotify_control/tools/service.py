"""Sign-in, status and sign-out tools."""

from __future__ import annotations

import asyncio
import secrets
import time
import urllib.parse
import webbrowser

from astra_plugin_sdk import BadArguments, Unauthorized, tool

from .. import auth
from ..tokens import get_token_manager
from .base import ToolBase


class ToolsService(ToolBase):
    @tool("Начать вход в Spotify: откроет браузер, дождётся разрешения и сохранит токены.")
    async def spotify_login(self) -> dict:
        settings = self._settings()
        client_id = settings.client_id
        redirect_uri = settings.redirect_uri
        verifier, challenge = auth.generate_pkce()
        state = secrets.token_urlsafe(16)
        self._pending = {
            "verifier": verifier,
            "state": state,
            "redirect_uri": redirect_uri,
        }
        url = auth.build_authorize_url(client_id, redirect_uri, state, challenge)
        opened = {"ok": False}

        def ready() -> None:
            opened["ok"] = bool(webbrowser.open(url))

        try:
            params = await asyncio.to_thread(
                auth.run_loopback, redirect_uri, settings.login_timeout, ready
            )
        except Exception:
            if not opened["ok"]:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            return {
                "status": "manual",
                "url": url,
                "message": (
                    "Браузер не вернул ответ. Открой ссылку из url, разреши доступ "
                    "и передай полный адрес, на который тебя перебросило, "
                    "в spotify_login_finish."
                ),
            }
        return await asyncio.to_thread(self._finish_login, params)

    @tool("Завершить вход вручную: передай полный адрес, на который перебросил браузер.")
    async def spotify_login_finish(self, redirect_url: str) -> dict:
        parsed = urllib.parse.urlparse((redirect_url or "").strip())
        params = {
            key: values[0] for key, values in urllib.parse.parse_qs(parsed.query).items()
        }
        if not params:
            raise BadArguments("В ссылке нет параметров — скопируй адрес целиком")
        return await asyncio.to_thread(self._finish_login, params)

    def _finish_login(self, params: dict) -> dict:
        pending = getattr(self, "_pending", None)
        if not pending:
            raise BadArguments("Сначала вызови spotify_login")
        if params.get("error"):
            raise BadArguments("Вход отменён в браузере")
        if params.get("state") != pending["state"]:
            raise BadArguments("Состояние входа не совпало — начни заново")
        code = params.get("code") or ""
        if not code:
            raise BadArguments("В ссылке нет кода авторизации")
        try:
            tokens = auth.exchange_code(
                self._settings().client_id,
                pending["redirect_uri"],
                code,
                pending["verifier"],
            )
        except auth.AuthError as exc:
            raise BadArguments(str(exc)) from exc
        get_token_manager().save({
            "v": 1,
            "access_token": tokens.get("access_token", ""),
            "refresh_token": tokens.get("refresh_token", ""),
            "expires_at": time.time() + float(tokens.get("expires_in") or 3600),
            "scopes": str(tokens.get("scope") or "").split(),
        })
        self._pending = None
        return {"status": "ok", "logged_in": True, "message": "Вход выполнен"}

    @tool("Состояние входа в Spotify: аккаунт, Premium, активное устройство и устройство из настроек.")
    async def spotify_status(self) -> dict:
        manager = get_token_manager()
        if not manager.has_tokens():
            return {"logged_in": False, "message": "Вход не выполнен"}
        scopes = manager.scopes()

        def _do(api):
            me = api.me()
            devices = api.devices()
            active = next((d for d in devices if d.get("active")), None)
            premium = api.premium(me)
            result = {
                "logged_in": True,
                "checked": True,
                "account": me.get("display_name") or me.get("id") or "",
                "premium": premium,
                "premium_known": premium is not None,
                "scopes": scopes,
                "active_device": active,
                "configured_device": api.configured_device(devices),
                "devices": devices,
            }
            if premium is None:
                result["premium_note"] = (
                    "Spotify больше не отдаёт признак Premium в профиле; "
                    "без активного устройства проверить его нельзя."
                )
            return result

        try:
            return await self._run(_do)
        except Unauthorized as exc:
            return {"logged_in": False, "message": str(exc)}
        except Exception as exc:  # status must always answer
            return {
                "logged_in": True,
                "checked": False,
                "scopes": scopes,
                "message": f"Не удалось проверить: {exc}",
            }

    @tool("Выйти из Spotify: стереть сохранённые токены с этого компьютера.")
    async def spotify_logout(self) -> dict:
        get_token_manager().clear()
        self._pending = None
        return {"status": "ok", "message": "Токены стёрты"}
