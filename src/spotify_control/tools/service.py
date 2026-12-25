"""Sign-in, status and sign-out tools."""

from __future__ import annotations

import asyncio
import secrets
import time
import urllib.parse
import webbrowser

from astra_plugin_sdk import BadArguments, NotConfigured, PluginError, Unauthorized, Unavailable, tool

from .. import auth
from ..tokens import get_token_manager
from .base import ToolBase


class ToolsService(ToolBase):
    def __init__(self) -> None:
        super().__init__()
        self._pending: dict | None = None

    @tool(
        "Войти в Spotify: откроет браузер, дождётся разрешения и сохранит вход. "
        "redirect_url — только для ручного завершения: полный адрес, на который перебросил браузер."
    )
    async def spotify_login(self, redirect_url: str = "") -> dict:
        address = (redirect_url or "").strip()
        if address:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(address).query)
            if not query:
                raise BadArguments("В ссылке нет параметров — скопируй адрес целиком")
            return await self._finish_login({key: values[0] for key, values in query.items()})

        settings = self._settings()
        verifier, challenge = auth.generate_pkce()
        state = secrets.token_urlsafe(16)
        redirect_uri = settings.redirect_uri
        url = auth.build_authorize_url(settings.client_id, redirect_uri, state, challenge)
        self._pending = {"verifier": verifier, "state": state, "redirect_uri": redirect_uri}
        try:
            params = await asyncio.to_thread(
                auth.run_loopback,
                redirect_uri,
                settings.login_timeout,
                lambda: webbrowser.open(url),
                state=state,
            )
        except auth.PortBusy as exc:
            await asyncio.to_thread(webbrowser.open, url)
            return self._manual(url, f"Браузер не сможет вернуть ответ: {exc}.")
        except TimeoutError:
            return self._manual(url, "Браузер не вернул ответ.")
        return await self._finish_login(params)

    @staticmethod
    def _manual(url: str, reason: str) -> dict:
        return {
            "status": "manual",
            "url": url,
            "message": (
                f"{reason} Открой ссылку из url, разреши доступ и передай полный адрес, "
                "на который тебя перебросило, в spotify_login как redirect_url."
            ),
        }

    async def _finish_login(self, params: dict) -> dict:
        try:
            return await asyncio.to_thread(self._exchange, params)
        finally:
            self.playback_changed()

    def _exchange(self, params: dict) -> dict:
        pending = self._pending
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
        except auth.AuthClientInvalid as exc:
            raise NotConfigured("client_id", str(exc)) from exc
        except auth.AuthUnavailable as exc:
            raise Unavailable(str(exc)) from exc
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
        if not await asyncio.to_thread(manager.has_tokens):
            return {"logged_in": False, "message": "Вход не выполнен"}
        scopes = await asyncio.to_thread(manager.scopes)

        def _do(api):
            me = api.me()
            devices = api.devices.list()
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
                "configured_device": api.devices.configured(devices),
                "devices": devices,
                **self._idle_note(devices),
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
        except PluginError as exc:  # status must always answer
            return {
                "logged_in": True,
                "checked": False,
                "scopes": scopes,
                "message": f"Не удалось проверить: {exc}",
            }

    @tool("Выйти из Spotify: стереть сохранённые токены с этого компьютера.")
    async def spotify_logout(self) -> dict:
        await asyncio.to_thread(get_token_manager().clear)
        self._pending = None
        self.playback_changed()
        return {"status": "ok", "message": "Токены стёрты"}
