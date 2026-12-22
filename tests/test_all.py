"""Tests against a fake Lidl; nothing leaves the machine."""

import asyncio
import json
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.lidl_coupons import api, coordinator, diagnostics, receipts
from custom_components.lidl_coupons.const import DOMAIN
from custom_components.lidl_coupons.rules import can_activate
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.http import current_request
from homeassistant.setup import async_setup_component

LIST = f"{api.COUPONS_URL}/v4/promotionslist"
SEG = f"{api.SEGMENTS_URL}/NL"
OK = {"access_token": "acc", "refresh_token": "new", "expires_in": 1200}


@pytest.fixture(autouse=True)
def _fast():
    with patch.object(api, "RETRY_DELAY", 0), patch.object(coordinator, "PAUSE", 0):
        yield


def coupon(id_, **extra):
    return {
        "id": id_, "title": f"Coupon {id_}", "type": "Standard", "isActivated": False,
        "isSpecial": True, "channel": "Store", "channels": ["Store"], "groups": [],
        "validity": {"start": "2020-01-01T00:00:00Z", "end": "2099-01-01T00:00:00Z"},
        **extra,
    }


def lidl(mock, coupons, post_status=200):
    mock.post(api.TOKEN_URL, json=OK)
    mock.get(SEG, json=["s1", "s2"])
    mock.get(LIST, json={"sections": [{"name": "AllStores", "promotions": coupons}]})
    for c in coupons:
        mock.post(f"{api.COUPONS_URL}/v2/promotions/{c['id']}/activation", status=post_status)


def calls(mock, part):
    """Return the requests whose address contains this."""
    return [c for c in mock.mock_calls if part in str(c[1])]


def activations(mock):
    return calls(mock, "/activation")


async def setup(hass, **options):
    entry = MockConfigEntry(domain=DOMAIN, data={"refresh_token": "old"}, options=options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


@pytest.mark.parametrize("kind", ["Standard", "Segmented", "AssignablePromotion"])
def test_real_dutch_shapes(kind):
    assert can_activate(coupon("a", type=kind, section="AllStores"))


@pytest.mark.parametrize("extra", [
    {"isActivated": True}, {"isProcessing": True}, {"isRedeemed": True}, {"id": None},
    {"type": "Assignable"}, {"section": "OtherStores"}, {"section": "SSC"},
    {"section": "OnlineShop"}, {"channel": "SSC", "channels": ["SSC"]}, {"groups": [1]},
    {"navigationURL": "https://x"}, {"levels": [1]}, {"availability": {"apologizeStatus": True}},
    {"validity": {"end": "2021-01-01T00:00:00"}}, {"validity": {"end": "odd"}},
    {"validity": {"start": "2098-01-01T00:00:00Z"}},
])
def test_left_alone(extra):
    assert not can_activate(coupon("a", **extra))


async def test_only_lidl_hosts(hass):
    client = api.LidlClient(async_get_clientsession(hass), "NL", "nl")
    for url in ("https://evil.example/", "http://coupons.lidlplus.com/", "https://coupons.lidlplus.com.evil.nl/"):
        with pytest.raises(api.LidlError):
            await client._request("GET", url, {})


async def test_activates_and_saves_new_token(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a"), coupon("b", isActivated=True), coupon("c")])
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["refresh_token"] == "new"
    assert len(activations(aioclient_mock)) == 2
    assert hass.states.get("sensor.lidl_coupons_active_coupons").state == "1"
    lists = calls(aioclient_mock, LIST)
    assert lists[0][3]["Segment-Ids"] == "s1,s2"
    assert len(calls(aioclient_mock, api.TOKEN_URL)) == 1


async def test_automatic_off_and_button(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a")])
    await setup(hass, auto_activate=False)
    assert activations(aioclient_mock) == []
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.lidl_coupons_activate_coupons"}, blocking=True)
    assert len(activations(aioclient_mock)) == 1


async def test_switch(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    entry = await setup(hass)
    eid = "switch.lidl_coupons_activate_automatically"
    assert hass.states.get(eid).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": eid}, blocking=True)
    assert hass.states.get(eid).state == "off"
    assert entry.options["auto_activate"] is False


@pytest.mark.parametrize(("status", "count"), [(429, 1), (403, 1), (409, 2)])
async def test_stops_when_refused(hass, aioclient_mock, status, count):
    lidl(aioclient_mock, [coupon("a"), coupon("b")], status)
    await setup(hass)
    assert len(activations(aioclient_mock)) == count


async def test_expired_sign_in_asks_again(hass, aioclient_mock):
    aioclient_mock.post(api.TOKEN_URL, status=400, json={"error": "invalid_grant"})
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    # Signing in again repairs the same entry.
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    form = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"next_step_id": "login"})
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"callback_url": callback(form)})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED


async def test_outage_does_not_ask_for_sign_in(hass, aioclient_mock):
    aioclient_mock.post(api.TOKEN_URL, status=503)
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert hass.config_entries.flow.async_progress() == []


async def start(hass, country="NL", method="login"):
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    menu = await hass.config_entries.flow.async_configure(form["flow_id"], {"country": country})
    assert menu["type"] == "menu"
    return await hass.config_entries.flow.async_configure(
        form["flow_id"], {"next_step_id": method})


def callback(form, state=None):
    query = parse_qs(urlsplit(form["description_placeholders"]["login_url"]).query)
    assert query["scope"] == ["openid offline_access lpapis"]
    return f"{api.REDIRECT_URI}?code=abc&state={state or query['state'][0]}"


async def test_sign_in(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    form = await start(hass)
    bad = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"callback_url": callback(form, "other")})
    assert bad["errors"] == {"base": "invalid_callback"}
    assert aioclient_mock.call_count == 0
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"callback_url": callback(form)})
    await hass.async_block_till_done()
    assert done["type"] == "create_entry"
    assert done["data"] == {"country": "NL", "language": "nl", "refresh_token": "new"}
    sent = parse_qs(aioclient_mock.mock_calls[0][2])
    assert sent["code"] == ["abc"] and sent["code_verifier"]


async def test_refused_code_gives_new_link(hass, aioclient_mock):
    aioclient_mock.post(api.TOKEN_URL, status=400)
    form = await start(hass)
    again = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"callback_url": callback(form)})
    assert again["errors"] == {"base": "invalid_auth"}
    assert again["description_placeholders"] != form["description_placeholders"]


TICKETS = f"{api.TICKETS_URL}/NL/tickets"
LINE = '<span id="purchase_list_line_{n}" class="article" {a}>{t}</span>'
RECEIPT = "".join([
    LINE.format(n=1, a="", t="OMSCHRIJVING   EUR"),
    # One line is split over several spans, as on real receipts.
    LINE.format(n=2, a='data-art-description="Peren"', t="Peren  "),
    LINE.format(n=2, a='data-art-description="Peren"', t="1,79 B"),
    LINE.format(n=3, a='data-promotion-id="x"', t="Lidl Plus korting  -0,60"),
    LINE.format(n=4, a='data-art-description="Bananen" data-art-quantity="1,26"', t="Bananen  2,51 B"),
    LINE.format(n=5, a='data-art-description="Bananen" data-art-quantity="1,26"', t="1,260 kg x 1,99 EUR/kg"),
    LINE.format(n=6, a="", t="In prijs verlaagd  -0,24"),
    '<span id="purchase_tender_information_7">Kaart 1234 3,46</span>',
])


def ticket(id_, date, total=3.46, savings=0.6):
    return {"id": id_, "date": date, "totalAmount": total, "savings": savings,
            "currency": {"code": "EUR"}}


async def test_receipts_are_off_by_default(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    await setup(hass)
    assert not calls(aioclient_mock, "tickets")
    assert hass.states.get("sensor.lidl_coupons_last_receipt").state == "unavailable"
    assert hass.states.get("switch.lidl_coupons_fetch_receipts").state == "off"


async def test_receipts(hass, aioclient_mock, freezer):
    freezer.move_to("2026-12-22T12:00:00Z")
    lidl(aioclient_mock, [])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", json=[
        ticket("new", "2026-12-16T10:49:10+00:00"),
        ticket("dec", "2026-12-02T10:00:00+00:00", 10, None),
        ticket("nov", "2026-11-30T23:30:00+00:00", 99, 9),
    ])
    aioclient_mock.get(f"{TICKETS}/new", json={
        "date": "2026-12-16T10:49:10", "store": {"name": "Dorp", "address": "Straat 1"},
        "barCode": "secret", "htmlPrintedReceipt": RECEIPT})
    entry = await setup(hass, receipts=True)
    state = hass.states.get("sensor.lidl_coupons_last_receipt")
    assert state.state == "3.46"
    assert state.attributes["date"] == "2026-12-16T10:49:10"
    assert state.attributes["items"] == [
        {"name": "Peren", "quantity": "1", "price": 1.79, "discount": 0.6},
        {"name": "Bananen", "quantity": "1,26", "price": 2.51, "discount": 0.24},
    ]
    assert not {"secret", "Straat 1"} & {str(v) for v in state.attributes.values()}
    assert float(hass.states.get("sensor.lidl_coupons_spent_this_month").state) == 13.46
    assert float(hass.states.get("sensor.lidl_coupons_lidl_plus_savings_this_month").state) == 0.6
    # An unchanged receipt is not downloaded again.
    await entry.runtime_data.async_refresh()
    assert len(calls(aioclient_mock, "/new")) == 1
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.lidl_coupons_fetch_receipts"}, blocking=True)
    assert hass.states.get("sensor.lidl_coupons_last_receipt").state == "unavailable"


@pytest.mark.parametrize("answer", [{"status": 500}, {"json": {"odd": 1}}, {"json": [{"id": "x"}]}])
async def test_broken_receipts_do_not_stop_coupons(hass, aioclient_mock, answer):
    lidl(aioclient_mock, [coupon("a")])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", **answer)
    entry = await setup(hass, receipts=True)
    assert entry.state is ConfigEntryState.LOADED
    assert len(activations(aioclient_mock)) == 1


async def test_january_shows_receipt_of_last_year(hass, aioclient_mock, freezer):
    freezer.move_to("2027-01-02T12:00:00Z")
    lidl(aioclient_mock, [])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", json=[])
    aioclient_mock.get(f"{TICKETS}?yearOffset=1", json=[ticket("old", "2026-12-30T10:00:00+00:00")])
    aioclient_mock.get(f"{TICKETS}/old", json={"date": "2026-12-30T10:00:00", "htmlPrintedReceipt": RECEIPT})
    await setup(hass, receipts=True)
    assert hass.states.get("sensor.lidl_coupons_last_receipt").state == "3.46"
    assert float(hass.states.get("sensor.lidl_coupons_spent_this_month").state) == 0


@pytest.mark.parametrize("text", ["{}", "  {}\n", "HTTP/2 302\nlocation: {}\ndate: x", "curl '{}' -H 'a: b'"])
def test_address_is_found_in_pasted_text(text):
    login = api.Login("NL", "nl")
    assert login.code_from(text.format(f"{api.REDIRECT_URI}?code=abc&state={login.state}")) == "abc"
    for wrong in ("", login.url, f"{api.REDIRECT_URI}?code=abc&state=other"):
        with pytest.raises(ValueError):
            login.code_from(wrong)


async def test_other_country(hass, aioclient_mock):
    aioclient_mock.post(api.TOKEN_URL, json=OK)
    aioclient_mock.get(f"{api.SEGMENTS_URL}/BE", json=[])
    aioclient_mock.get(LIST, json={"sections": []})
    hass.config.language = "fr"
    form = await start(hass, "BE")
    query = parse_qs(urlsplit(form["description_placeholders"]["login_url"]).query)
    assert query["Country"] == ["BE"] and query["language"] == ["fr-BE"]
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"callback_url": callback(form)})
    await hass.async_block_till_done()
    assert done["data"]["country"] == "BE"
    sent = calls(aioclient_mock, LIST)[0][3]
    assert sent["Country"] == "BE" and sent["Accept-Language"] == "fr"


def test_articles_only_when_they_add_up():
    detail = {"date": "2026-12-16T10:00:00", "htmlPrintedReceipt": RECEIPT}
    assert len(receipts.summary(detail, 3.46)["items"]) == 2
    assert "items" not in receipts.summary(detail, 9.99)


async def test_reports_when_lidl_stays_broken(hass, aioclient_mock, freezer):
    lidl(aioclient_mock, [])
    entry = await setup(hass)
    issues = ir.async_get(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEG, json=[])
    aioclient_mock.post(api.TOKEN_URL, json=OK)
    aioclient_mock.get(LIST, json={"changed": 1})
    await entry.runtime_data.async_refresh()
    assert not issues.async_get_issue(DOMAIN, "coupons_problem")
    freezer.tick(25 * 3600)
    await entry.runtime_data.async_refresh()
    assert issues.async_get_issue(DOMAIN, "coupons_problem")
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    await entry.runtime_data.async_refresh()
    assert not issues.async_get_issue(DOMAIN, "coupons_problem")


async def test_reports_when_activation_stops_working(hass, aioclient_mock, freezer):
    lidl(aioclient_mock, [coupon("a"), coupon("b")], 404)
    entry = await setup(hass)
    freezer.tick(25 * 3600)
    await entry.runtime_data.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "coupons_problem")


async def test_bookmark(hass, aioclient_mock, hass_client_no_auth):
    lidl(aioclient_mock, [])
    assert await async_setup_component(hass, "http", {})
    step = await start(hass, method="bookmark")
    assert step["type"] == "external"
    browser = await hass_client_no_auth()
    page = await browser.get(step["url"])
    text = await page.text()
    assert page.status == 200 and "accounts.lidl.com/connect/authorize" in text
    state = step["url"].split("state=")[1]
    login = hass.data[DOMAIN][state][1]
    assert login.verifier not in text  # the secret half never leaves Home Assistant
    for wrong in ("code=abc", "code=abc&state=other", f"state={state}"):
        assert (await browser.get(f"/api/lidl_coupons/callback?{wrong}")).status == 404
    address = f"/api/lidl_coupons/callback?code=abc&state={state}"
    assert (await browser.get(address)).status == 200
    assert (await browser.get(address)).status == 404  # works once
    done = await hass.config_entries.flow.async_configure(step["flow_id"])
    await hass.async_block_till_done()
    assert done["type"] == "create_entry"
    assert done["data"]["refresh_token"] == "new"


async def test_bookmark_page_has_a_full_address(hass):
    """The frontend refuses to open anything else."""
    assert await async_setup_component(hass, "http", {})
    request = Mock(headers={"HA-Frontend-Base": "http://ha.local:8123"})
    token = current_request.set(request)
    try:
        step = await start(hass, method="bookmark")
    finally:
        current_request.reset(token)
    assert step["url"].startswith("http://ha.local:8123/api/lidl_coupons/connect?state=")


async def test_bookmark_expires_with_the_flow(hass, hass_client_no_auth):
    assert await async_setup_component(hass, "http", {})
    step = await start(hass, method="bookmark")
    hass.config_entries.flow.async_abort(step["flow_id"])
    browser = await hass_client_no_auth()
    assert (await browser.get(step["url"])).status == 404


EXCHANGE = f"{api.POINTS_URL}/v2/NL/exchange/"


def reward(id_, name, points, **extra):
    return {"id": id_, "summary": name, "points": points, "state": "Available",
            "exchangeButtonIsEnabled": True, "isDisabled": False, "isBlocked": False, **extra}


def points(mock, pages, total=500):
    count = sum(len(p) for p in pages)
    mock.get(f"{TICKETS}?yearOffset=0", json=[
        {**ticket("new", "2026-12-16T10:49:10+00:00"), "storeCode": "NL0001"}])
    mock.get(f"{api.POINTS_URL}/v2/NL/summary", json={"total": total, "upcoming": 24, "expired": 0})
    for number, items in enumerate(pages, 1):
        mock.get(
            f"{api.POINTS_URL}/v10/NL/marketplace/all?languageCode=nl&storeId=NL0001"
            f"&page={number}&include=items",
            json={"items": items, "total": count, "pointsToExpire": 0, "nextExpirationDate": None})


PAGES = [[reward("R2", "IJs", 600, state="InsufficientPoints"), reward("R1", "Prei", 40)],
         [reward("R3", "Prei", 40)]]
SELECT, EXCHANGE_BUTTON = "select.lidl_coupons_reward", "button.lidl_coupons_exchange_points_for_the_reward"


def exchanges(mock):
    return calls(mock, EXCHANGE)


async def choose(hass, option="Prei (40)"):
    await hass.services.async_call(
        "select", "select_option", {"entity_id": SELECT, "option": option}, blocking=True)


async def press(hass):
    await hass.services.async_call("button", "press", {"entity_id": EXCHANGE_BUTTON}, blocking=True)


async def test_points_are_off_by_default(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    await setup(hass)
    assert not calls(aioclient_mock, "mypoints")
    assert hass.states.get("sensor.lidl_coupons_points").state == "unavailable"


async def test_points_and_rewards(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    await setup(hass, exchange=True, points=True)
    state = hass.states.get("sensor.lidl_coupons_points")
    assert state.state == "500" and state.attributes["upcoming"] == 24
    state = hass.states.get("sensor.lidl_coupons_available_rewards")
    assert state.state == "2"
    assert state.attributes["rewards"][0] == {"name": "IJs", "points": 600, "available": False}
    assert hass.states.get(SELECT).attributes["options"] == ["Prei (40)", "Prei (40) R3"]
    assert exchanges(aioclient_mock) == []


async def test_exchange_once(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    aioclient_mock.post(f"{EXCHANGE}R1?storeId=NL0001")
    entry = await setup(hass, exchange=True, points=True)
    assert hass.states.get(EXCHANGE_BUTTON).state == "unavailable"
    await choose(hass)
    assert exchanges(aioclient_mock) == []  # choosing costs nothing
    results = await asyncio.gather(
        *(entry.runtime_data.async_exchange() for _ in range(2)), return_exceptions=True)
    assert [type(r).__name__ for r in results] == ["NoneType", "HomeAssistantError"]
    assert len(exchanges(aioclient_mock)) == 1
    assert hass.states.get(SELECT).state == "unknown"
    assert hass.states.get(EXCHANGE_BUTTON).state == "unavailable"


@pytest.mark.parametrize("change", [{"points": 50}, {"state": "NoStock"}])
async def test_no_exchange_when_reward_changed(hass, aioclient_mock, change):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    await setup(hass, exchange=True, points=True)
    await choose(hass)
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    points(aioclient_mock, [[{**reward("R1", "Prei", 40), **change}]])
    with pytest.raises(HomeAssistantError) as err:
        await press(hass)
    assert err.value.translation_key == "reward_changed"
    assert exchanges(aioclient_mock) == []


@pytest.mark.parametrize(("answer", "key"), [
    ({"status": 409}, "not_exchanged"), ({"status": 500}, "exchange_unknown"),
    ({"exc": TimeoutError()}, "exchange_unknown")])
async def test_failed_exchange_is_not_repeated(hass, aioclient_mock, answer, key):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    aioclient_mock.post(f"{EXCHANGE}R1?storeId=NL0001", **answer)
    await setup(hass, exchange=True, points=True)
    await choose(hass)
    with pytest.raises(HomeAssistantError) as err:
        await press(hass)
    assert err.value.translation_key == key
    assert len(exchanges(aioclient_mock)) == 1


async def test_choice_is_forgotten(hass, aioclient_mock, freezer):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    await setup(hass, exchange=True, points=True)
    await choose(hass)
    assert hass.states.get(SELECT).state == "Prei (40)"
    freezer.tick(601)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SELECT).state == "unknown"


async def test_broken_points_do_not_stop_coupons(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a")])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", status=500)
    entry = await setup(hass, points=True)
    assert entry.state is ConfigEntryState.LOADED
    assert len(activations(aioclient_mock)) == 1


def offer(title, start="2020-01-01T00:00:01Z", **extra):
    return {"title": title, "brand": "Merk", "imageUrl": "https://static/x.jpg",
            "startValidityDateUTC": start, "endValidityDateUTC": "2099-01-01T00:00:00Z",
            "priceBox": {"priceSymbol": "€", "discountMessage": "25% KORTING",
                         "largePartNumeric": 1.49, "smallPartNumeric": 1.99}, **extra}


def offers(mock, store="NL0001", items=None):
    mock.get(f"{api.OFFERS_URL}/NL/{store}/offers", json={"offers": items if items is not None else [
        offer("Later", "2098-01-01T00:00:00Z"), offer("Koffie"),
        offer("Wijn", priceBox={"largePartString": "vanaf 2,10"}), offer("Kaas", priceBox=None)]})


OFFERS = "sensor.lidl_coupons_offers"


async def test_offers_are_off_by_default(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    await setup(hass)
    assert not calls(aioclient_mock, api.OFFERS_URL)
    assert hass.states.get(OFFERS).state == "unavailable"


async def test_offers_without_the_account(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    offers(aioclient_mock, "NL0002")
    await setup(hass, offers=True, store="NL0002")
    state = hass.states.get(OFFERS)
    assert state.state == "3" and len(state.attributes["offers"]) == 4
    found = {o["name"]: o for o in state.attributes["offers"]}
    assert found["Koffie"]["price"] == 1.49 and found["Koffie"]["old_price"] == 1.99
    assert found["Koffie"]["unit"] == "€"
    assert found["Wijn"]["price"] == "vanaf 2,10" and found["Kaas"]["price"] is None
    assert "Authorization" not in calls(aioclient_mock, api.OFFERS_URL)[0][3]
    assert not calls(aioclient_mock, TICKETS)


async def test_offers_of_the_store_on_the_receipt(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, [[]])
    offers(aioclient_mock)
    await setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.lidl_coupons_fetch_offers"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(OFFERS).attributes["store"] == "NL0001"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.lidl_coupons_fetch_offers"}, blocking=True)
    assert hass.states.get(OFFERS).state == "unavailable"


@pytest.mark.parametrize("items", [[{"changed": 1}], [offer("x", "odd")], [offer("x", "2020-01-01")]])
async def test_broken_offers_do_not_stop_coupons(hass, aioclient_mock, items):
    lidl(aioclient_mock, [coupon("a")])
    offers(aioclient_mock, items=items)
    entry = await setup(hass, offers=True, store="NL0001")
    assert len(activations(aioclient_mock)) == 1
    assert hass.states.get(OFFERS).state == "unavailable"
    assert "offers" in entry.runtime_data.problems


async def test_choose_store(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    offers(aioclient_mock, "NL0002")
    aioclient_mock.get(f"{api.STORES_URL}/NL", json=[
        {"storeKey": "NL0002", "locality": "Dorp", "address": "Straat 1", "postalCode": "1234 AB"},
        {"storeKey": "NL0003"}])
    entry = await setup(hass, offers=True, points=False, store="NL0002")
    form = await hass.config_entries.options.async_init(entry.entry_id)
    choices = next(iter(form["data_schema"].schema.values())).config["options"]
    assert choices[0] == {"value": "NL0002", "label": "Dorp, Straat 1, 1234 AB"}
    await hass.config_entries.options.async_configure(form["flow_id"], {"store": "NL0002", "exchange": True})
    assert entry.options == {"offers": True, "points": False, "store": "NL0002", "exchange": True}
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(form["flow_id"], {})
    await hass.async_block_till_done()
    assert "store" not in entry.options and entry.options["offers"] is True
    assert entry.options["exchange"] is False


async def test_no_stores_when_lidl_is_away(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    entry = await setup(hass)
    aioclient_mock.get(f"{api.STORES_URL}/NL", status=500)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["reason"] == "cannot_connect"


async def test_diagnostics_have_nothing_personal(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("geheim")])
    points(aioclient_mock, PAGES, total=98765)
    offers(aioclient_mock)
    entry = await setup(hass, points=True, offers=True, store="NL0001")
    result = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert result["counts"]["rewards"] == 3 and result["counts"]["offers"] == 4
    text = json.dumps(result)
    for private in ("NL0001", "98765", "geheim", "old", "new", "acc"):
        assert private not in text


async def test_a_refusal_stops_the_rest(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", status=429)
    offers(aioclient_mock)
    await setup(hass, receipts=True, points=True, offers=True, store="NL0001")
    assert len(calls(aioclient_mock, TICKETS)) == 1
    assert not calls(aioclient_mock, "mypoints") + calls(aioclient_mock, api.OFFERS_URL)


async def test_choice_ends_when_the_reward_is_gone(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    entry = await setup(hass, exchange=True, points=True)
    await choose(hass)
    assert hass.states.get(EXCHANGE_BUTTON).state != "unavailable"
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    points(aioclient_mock, [[]])
    await entry.runtime_data.async_refresh()
    assert hass.states.get(EXCHANGE_BUTTON).state == "unavailable"


async def test_coupons_show_until_when(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("b", isActivated=True)])
    await setup(hass)
    assert hass.states.get("sensor.lidl_coupons_active_coupons").attributes["coupons"] == [
        {"name": "Coupon b", "until": "2099-01-01T00:00:00Z"}]
    assert len(calls(aioclient_mock, SEG)) == 1


async def test_one_stubborn_coupon_is_not_a_problem(hass, aioclient_mock, freezer):
    lidl(aioclient_mock, [coupon("a")], 409)
    entry = await setup(hass)
    freezer.tick(25 * 3600)
    await entry.runtime_data.async_refresh()
    assert not entry.runtime_data.problems


async def test_choice_does_not_move_to_a_namesake(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    entry = await setup(hass, exchange=True, points=True)
    await choose(hass)  # R1; R3 has the same name and price
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    points(aioclient_mock, [[reward("R3", "Prei", 40)]])
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.chosen_reward is None
    assert hass.states.get(SELECT).state == "unknown"


async def test_bookmark_survives_a_reload(hass):
    assert await async_setup_component(hass, "http", {})
    step = await start(hass, method="bookmark")
    again = await hass.config_entries.flow.async_configure(step["flow_id"])
    assert again["url"] == step["url"]


async def test_refusal_halfway_keeps_the_list(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a")])
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{api.COUPONS_URL}/v2/promotions/b/activation", status=429)
    lidl(aioclient_mock, [coupon("a"), coupon("b")])
    entry = await setup(hass)
    assert entry.runtime_data.last_update_success
    assert hass.states.get("sensor.lidl_coupons_active_coupons").state == "1"
    assert len(calls(aioclient_mock, LIST)) == 2  # first read, then the activating one


async def test_changed_coupons_are_reported(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    entry = await setup(hass)
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [coupon("a", validity="odd")])
    await entry.runtime_data.async_refresh()
    assert not entry.runtime_data.last_update_success
    assert "coupons" in entry.runtime_data.problems


async def test_switch_off_while_reading(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    offers(aioclient_mock)
    entry = await setup(hass, offers=True, store="NL0001")
    lidl_coordinator = entry.runtime_data

    async def slow(_store):
        hass.config_entries.async_update_entry(entry, options={"offers": False})
        return "data"

    with patch.object(lidl_coordinator.client, "offers", slow):
        await lidl_coordinator.async_refresh()
    assert lidl_coordinator.data.offers is None


async def test_button_tells_when_it_fails(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a"), coupon("b")], 429)
    await setup(hass, auto_activate=False)
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.lidl_coupons_activate_coupons"}, blocking=True)
    assert err.value.translation_key == "not_activated"


async def test_month_belongs_to_the_amount(hass, aioclient_mock, freezer):
    freezer.move_to("2026-12-22T12:00:00Z")
    lidl(aioclient_mock, [])
    aioclient_mock.get(f"{TICKETS}?yearOffset=0", json=[ticket("new", "2026-12-16T10:49:10+00:00")])
    aioclient_mock.get(f"{TICKETS}/new", json={"date": "2026-12-16T10:49:10"})
    entry = await setup(hass, receipts=True)
    freezer.move_to("2027-01-02T12:00:00Z")
    entry.runtime_data.async_update_listeners()
    state = hass.states.get("sensor.lidl_coupons_spent_this_month")
    assert state.state == "3.46" and state.attributes["last_reset"].startswith("2026-12-01")


async def test_exchanging_is_off_unless_allowed(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    points(aioclient_mock, PAGES)
    entry = await setup(hass, points=True, exchange=True)
    assert hass.states.get(SELECT) and hass.states.get(EXCHANGE_BUTTON)
    hass.config_entries.async_update_entry(entry, options={"points": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = er.async_get(hass)
    for entity_id in (SELECT, EXCHANGE_BUTTON):  # really gone, not just unavailable
        assert hass.states.get(entity_id) is None and registry.async_get(entity_id) is None
    assert hass.states.get("sensor.lidl_coupons_points").state == "500"


async def retry_for(hass, freezer, hours):
    """Let time pass in steps of ten minutes, as Home Assistant retries the setup."""
    for _ in range(hours * 6):
        freezer.tick(601)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(("status", "most"), [(429, 6), (500, 32)])
async def test_setup_retries_are_gentle(hass, aioclient_mock, freezer, status, most):
    aioclient_mock.post(api.TOKEN_URL, json=OK)
    aioclient_mock.get(SEG, json=[])
    aioclient_mock.get(LIST, status=status)
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await retry_for(hass, freezer, 30)
    assert 2 <= len(calls(aioclient_mock, LIST)) <= most
    assert len(calls(aioclient_mock, api.TOKEN_URL)) <= most
    assert ir.async_get(hass).async_get_issue(DOMAIN, "coupons_problem")
    # It recovers by itself.
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    await retry_for(hass, freezer, 7)
    assert entry.state is ConfigEntryState.LOADED
    assert not ir.async_get(hass).async_get_issue(DOMAIN, "coupons_problem")


async def test_setup_retries_soon_without_internet(hass, aioclient_mock, freezer):
    aioclient_mock.post(api.TOKEN_URL, exc=TimeoutError)
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    aioclient_mock.clear_requests()
    lidl(aioclient_mock, [])
    freezer.tick(601)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("sections", [
    [{"name": "AllStores", "offers": []}],
    [{"name": "AllStores", "promotions": [{"id": "a", "active": True}]}],
])
async def test_renamed_fields_are_not_an_empty_list(hass, aioclient_mock, sections):
    aioclient_mock.post(api.TOKEN_URL, json=OK)
    aioclient_mock.get(SEG, json=[])
    aioclient_mock.get(LIST, json={"sections": sections})
    assert (await setup(hass)).state is ConfigEntryState.SETUP_RETRY
    assert activations(aioclient_mock) == []


async def test_gives_up_after_a_few_failures(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon(str(n)) for n in range(10)], 500)
    await setup(hass)
    assert len(activations(aioclient_mock)) == 3


async def test_no_receipt_number_in_the_log(hass, aioclient_mock, caplog):
    aioclient_mock.get(f"{api.TICKETS_URL}/NL/tickets/12345", status=500)
    lidl(aioclient_mock, [])
    client = api.LidlClient(async_get_clientsession(hass), "NL", "nl", "old")
    with pytest.raises(api.LidlError) as err:
        await client.receipt("12345")
    assert "12345" not in str(err.value) and "500" in str(err.value)


async def test_removing_deletes_the_repair_message(hass, aioclient_mock, freezer):
    aioclient_mock.post(api.TOKEN_URL, status=503)
    entry = await setup(hass)
    await retry_for(hass, freezer, 25)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "coupons_problem")
    await hass.config_entries.async_remove(entry.entry_id)
    assert not ir.async_get(hass).async_get_issue(DOMAIN, "coupons_problem")


TODO = "todo.lidl_coupons_coupons"


async def tick(hass, item, on):
    await hass.services.async_call(
        "todo", "update_item",
        {"entity_id": TODO, "item": item, "status": "completed" if on else "needs_action"},
        blocking=True)


async def items(hass):
    answer = await hass.services.async_call(
        "todo", "get_items", {"entity_id": TODO, "status": ["completed", "needs_action"]},
        blocking=True, return_response=True)
    return {i["uid"]: i["status"] for i in answer[TODO]["items"]}


async def test_coupon_that_is_turned_off_stays_off(hass, aioclient_mock):
    coupons = [coupon("a", isActivated=True), coupon("b", isActivated=True), coupon("c", type="Assignable")]
    lidl(aioclient_mock, coupons)
    aioclient_mock.delete(f"{api.COUPONS_URL}/v2/promotions/a/activation", status=204)
    entry = await setup(hass)
    assert await items(hass) == {"a": "completed", "b": "completed"}
    await tick(hass, "a", False)
    assert await items(hass) == {"a": "needs_action", "b": "completed"}
    assert hass.states.get("sensor.lidl_coupons_active_coupons").state == "1"
    assert entry.options["kept_off"] == ["a"]
    # Not turned on again by a refresh, the button or a restart.
    aioclient_mock.clear_requests()
    coupons[0]["isActivated"] = False
    lidl(aioclient_mock, coupons)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.lidl_coupons_activate_coupons"}, blocking=True)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert activations(aioclient_mock) == []
    assert await items(hass) == {"a": "needs_action", "b": "completed"}
    # Until the user ticks it.
    await tick(hass, "a", True)
    assert [c[0] for c in activations(aioclient_mock)] == ["POST"]
    assert await items(hass) == {"a": "completed", "b": "completed"}
    assert entry.options["kept_off"] == []


async def test_failed_change_changes_nothing(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a", isActivated=True)])
    aioclient_mock.delete(f"{api.COUPONS_URL}/v2/promotions/a/activation", status=500)
    entry = await setup(hass)
    with pytest.raises(HomeAssistantError) as err:
        await tick(hass, "a", False)
    assert err.value.translation_key == "not_changed"
    assert await items(hass) == {"a": "completed"}
    assert entry.options["kept_off"] == []
    # Another name is not a change.
    await hass.services.async_call(
        "todo", "update_item", {"entity_id": TODO, "item": "a", "rename": "x"}, blocking=True)
    assert len(activations(aioclient_mock)) == 1


async def test_change_during_a_refresh_is_kept(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a", isActivated=True)])
    aioclient_mock.delete(f"{api.COUPONS_URL}/v2/promotions/a/activation", status=204)
    entry = await setup(hass)
    lidl_coordinator = entry.runtime_data
    fetched, go = asyncio.Event(), asyncio.Event()

    async def slow(*_):
        fetched.set()
        await go.wait()

    with patch.object(lidl_coordinator, "_optional", slow):
        refresh = hass.async_create_task(lidl_coordinator.async_refresh())
        await fetched.wait()
        await tick(hass, "a", False)
        go.set()
        await refresh
    assert await items(hass) == {"a": "needs_action"}


async def test_forgets_coupons_that_are_gone(hass, aioclient_mock):
    lidl(aioclient_mock, [coupon("a", isActivated=True)])
    entry = await setup(hass, kept_off=["a", "old"])
    assert entry.options["kept_off"] == ["a"]


FLYER = {
    "id": "f", "title": "21/12 - 27/12", "name": "Folder - Week 52",
    "startDate": "2026-12-17T00:00:00", "endDate": "2026-12-27T00:00:00",
    "offerStartDate": "2026-12-21T00:00:00", "offerEndDate": "2026-12-27T00:00:00",
    "viewUrl": "https://www.lidl.nl/l/folders/x/ar/0", "thumbnailUrl": "https://x/y.jpg",
}


async def test_leaflets(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    address = f"{api.LEAFLETS_URL}/NL/Brochures"
    aioclient_mock.get(address, json=[{"id": "", "name": "Folders", "flyers": [FLYER]}])
    await setup(hass, leaflets=True)
    state = hass.states.get("sensor.lidl_coupons_leaflets")
    assert state.state == "1"
    assert state.attributes["leaflets"] == [{
        "name": "Folder - Week 52", "title": "21/12 - 27/12", "from": "2026-12-21",
        "until": "2026-12-27", "url": FLYER["viewUrl"], "image": FLYER["thumbnailUrl"]}]
    assert "Authorization" not in calls(aioclient_mock, address)[0][3]


async def test_card(hass, aioclient_mock, hass_client, caplog):
    number = "00123456789012345"
    lidl(aioclient_mock, [])
    address = f"{api.CARD_URL}/NL/loyalty"
    aioclient_mock.get(address, text=number)
    entry = await setup(hass, card=True)
    state = hass.states.get("image.lidl_coupons_lidl_plus_card")
    assert number not in str(state.as_dict()) and number not in caplog.text
    assert entry.runtime_data.data.card == number
    picture = await (await hass_client()).get("/api/image_proxy/image.lidl_coupons_lidl_plus_card")
    assert picture.content_type == "image/svg+xml" and b"<svg" in await picture.read()
    report = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert report["counts"]["card_read"] and number not in json.dumps(report)
    # The number does not change, so it is asked once.
    await entry.runtime_data.async_refresh()
    assert len(calls(aioclient_mock, address)) == 1


@pytest.mark.parametrize("answer", [{"json": {"other": 1}}, {"json": ""}, {"status": 403}])
async def test_broken_card_does_not_stop_coupons(hass, aioclient_mock, answer):
    lidl(aioclient_mock, [coupon("a")])
    aioclient_mock.get(f"{api.CARD_URL}/NL/loyalty", **answer)
    entry = await setup(hass, card=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("image.lidl_coupons_lidl_plus_card").state == "unavailable"
    assert len(activations(aioclient_mock)) == 1


async def test_card_and_leaflets_are_off_by_default(hass, aioclient_mock):
    lidl(aioclient_mock, [])
    await setup(hass)
    assert not calls(aioclient_mock, "/loyalty") and not calls(aioclient_mock, "Brochures")
