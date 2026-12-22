"""Sign-in without developer tools: a one-time bookmark that the user clicks on Lidl's site.

The browser cannot open the callback address of the phone app. On accounts.lidl.com the
bookmark asks Lidl for the same answer as a web page, reads the one-time code from it and
sends that to Home Assistant. It does not read the password, cookies or anything else. The
code is useless without the PKCE verifier, which stays in Home Assistant.
"""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from homeassistant.components import http
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import UnknownFlow
from homeassistant.helpers.config_entry_oauth2_flow import HEADER_FRONTEND_BASE

from .api import Login
from .const import DOMAIN

CONNECT_PATH = "/api/lidl_coupons/connect"
CALLBACK_PATH = "/api/lidl_coupons/callback"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

TEXTS = {
    "en": {
        "title": "Connect Lidl Plus",
        "drag": "Drag this button to your bookmarks bar:",
        "button": "Connect Lidl",
        "bar": "No bookmarks bar? Press Ctrl+Shift+B, or Cmd+Shift+B on a Mac. Dragging does not work? Right-click the button, copy the link, add a bookmark yourself and paste the link as its address (URL).",
        "open": "Open Lidl's website",
        "click": "Click the bookmark there. If Lidl asks you to sign in, do so and click the bookmark again.",
        "privacy": "The bookmark only passes on a one-time code. It does not read your password. You can delete it afterwards.",
        "done": "Received. You can close this tab, delete the bookmark and go back to Home Assistant.",
        "expired": "This sign-in has expired. Start again in Home Assistant and use the new bookmark.",
    },
    "nl": {
        "title": "Lidl Plus koppelen",
        "drag": "Sleep deze knop naar je bladwijzerbalk:",
        "button": "Koppel Lidl",
        "bar": "Geen bladwijzerbalk? Druk op Ctrl+Shift+B, of Cmd+Shift+B op een Mac. Lukt slepen niet? Klik met rechts op de knop, kopieer de link, voeg zelf een bladwijzer toe en plak de link als adres (URL).",
        "open": "Open de website van Lidl",
        "click": "Klik daar op de bladwijzer. Vraagt Lidl om in te loggen, doe dat dan en klik nog een keer op de bladwijzer.",
        "privacy": "De bladwijzer geeft alleen een eenmalige code door. Hij leest je wachtwoord niet. Je kunt hem daarna verwijderen.",
        "done": "Ontvangen. Je kunt dit tabblad sluiten, de bladwijzer verwijderen en teruggaan naar Home Assistant.",
        "expired": "Deze inlogpoging is verlopen. Begin opnieuw in Home Assistant en gebruik de nieuwe bladwijzer.",
    },
}

BOOKMARK = """(async()=>{
const login=%LOGIN%,back=%BACK%,site='https://accounts.lidl.com';
if(location.origin!==site){location.href=site+'/';return}
const answer=await fetch(login+'&response_mode=form_post',{credentials:'same-origin'});
const page=new DOMParser().parseFromString(await answer.text(),'text/html');
const value=name=>page.querySelector('input[name='+name+']')?.value;
if(value('code')&&value('state')===new URL(login).searchParams.get('state'))
location.href=back+'?'+new URLSearchParams({code:value('code'),state:value('state')});
else location.href=login;
})()"""

PAGE = """<!doctype html><html lang="%LANG%"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>%title%</title>
<style>body{font:18px/1.5 system-ui;max-width:36em;margin:3em auto;padding:0 1em;color-scheme:light dark}
li{margin:1.2em 0}small{opacity:.75}#b{display:inline-block;margin:.5em 0;padding:.5em 1em;border-radius:.5em;
background:#0050aa;color:#fff000;font-weight:700;text-decoration:none;cursor:grab}</style>
<h1>%title%</h1><ol><li>%drag%<br><a id="b" href="#">%button%</a><br><small>%bar%</small></li>
<li><a href="https://accounts.lidl.com/" target="_blank" rel="noreferrer">%open%</a></li><li>%click%</li></ol>
<p><small>%privacy%</small></p>
<script>const b=document.getElementById('b');
b.href='javascript:'+encodeURIComponent(%CODE%.replace('%BACK%',()=>JSON.stringify(location.origin+%PATH%)));
b.onclick=e=>e.preventDefault();</script></html>"""


def _texts(hass: HomeAssistant) -> tuple[str, dict[str, str]]:
    language = "nl" if hass.config.language.startswith("nl") else "en"
    return language, TEXTS[language]


def _script(value: str) -> str:
    """Return a JavaScript string that is safe inside a script element."""
    return json.dumps(value).replace("<", "\\u003c")


def _logins(hass: HomeAssistant) -> dict[str, tuple[str, Login]]:
    return hass.data.setdefault(DOMAIN, {})


@callback
def async_wait_for(hass: HomeAssistant, flow_id: str, login: Login) -> str:
    """Accept the code of this sign-in and return the address of the help page."""
    if DOMAIN not in hass.data:
        hass.http.register_view(ConnectView())
        hass.http.register_view(CallbackView())
    _logins(hass)[login.state] = (flow_id, login)
    # The frontend only opens a full address, and tells which one the browser uses.
    request = http.current_request.get()
    base = request.headers.get(HEADER_FRONTEND_BASE, "") if request else ""
    return f"{base}{CONNECT_PATH}?state={login.state}"


@callback
def async_forget(hass: HomeAssistant, flow_id: str) -> None:
    """Drop the sign-ins of a flow that ended."""
    logins = hass.data.get(DOMAIN, {})
    for state in [key for key, value in logins.items() if value[0] == flow_id]:
        del logins[state]


class ConnectView(HomeAssistantView):
    """Page with the bookmark. The random state is the key to this page."""

    url = CONNECT_PATH
    name = "api:lidl_coupons:connect"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        """Show the page."""
        hass = request.app[KEY_HASS]
        language, texts = _texts(hass)
        found = _logins(hass).get(request.query.get("state", ""))
        if not found:
            return web.Response(text=texts["expired"], status=404, headers=HEADERS)
        page = PAGE.replace("%LANG%", language)
        for key, text in texts.items():
            page = page.replace(f"%{key}%", text)
        code = BOOKMARK.replace("%LOGIN%", json.dumps(found[1].url))
        page = page.replace("%CODE%", _script(code)).replace(
            "%PATH%", _script(CALLBACK_PATH)
        )
        return web.Response(text=page, content_type="text/html", headers=HEADERS)


class CallbackView(HomeAssistantView):
    """Receives the one-time code from the bookmark."""

    url = CALLBACK_PATH
    name = "api:lidl_coupons:callback"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        """Pass the code to the waiting config flow, once."""
        hass = request.app[KEY_HASS]
        texts = _texts(hass)[1]
        code = request.query.get("code")
        found = (
            _logins(hass).pop(request.query.get("state", ""), None) if code else None
        )
        if found:
            data: dict[str, Any] = {"code": code}
            try:
                await hass.config_entries.flow.async_configure(found[0], data)
            except UnknownFlow:
                found = None
        return web.Response(
            text=texts["done" if found else "expired"],
            status=200 if found else 404,
            headers=HEADERS,
        )
