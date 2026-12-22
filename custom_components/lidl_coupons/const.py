"""Constants for Lidl Coupons."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from homeassistant.const import CONF_COUNTRY, CONF_LANGUAGE

DOMAIN = "lidl_coupons"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_AUTO_ACTIVATE = "auto_activate"
CONF_RECEIPTS = "receipts"
CONF_POINTS = "points"
CONF_OFFERS = "offers"
CONF_LEAFLETS = "leaflets"
CONF_CARD = "card"
CONF_STORE = "store"
CONF_EXCHANGE = "exchange"  # off: spending points must be a deliberate choice
CONF_KEPT_OFF = "kept_off"  # coupons that the user turned off
OPTIONAL = (CONF_RECEIPTS, CONF_POINTS, CONF_OFFERS, CONF_LEAFLETS, CONF_CARD)
SETTINGS = (CONF_AUTO_ACTIVATE, *OPTIONAL)
PARTS = ("coupons", *OPTIONAL)  # can have a problem
CONF_CALLBACK = "callback_url"

DEFAULT_COUNTRY = "NL"
# Lidl Plus countries with their languages. Only NL is tested; see the README.
COUNTRIES = {
    "AT": ("de",),
    "BE": ("nl", "fr", "de"),
    "BG": ("bg",),
    "CH": ("de", "fr", "it"),
    "CY": ("el", "en"),
    "CZ": ("cs",),
    "DE": ("de",),
    "DK": ("da",),
    "EE": ("et",),
    "ES": ("es",),
    "FI": ("fi",),
    "FR": ("fr",),
    "GB": ("en",),
    "GR": ("el",),
    "HR": ("hr",),
    "HU": ("hu",),
    "IE": ("en",),
    "IT": ("it",),
    "LT": ("lt",),
    "LU": ("fr", "de"),
    "LV": ("lv",),
    "MT": ("en", "mt"),
    "NL": ("nl",),
    "PL": ("pl",),
    "PT": ("pt",),
    "RO": ("ro",),
    "RS": ("sr",),
    "SE": ("sv",),
    "SI": ("sl",),
    "SK": ("sk",),
}
UPDATE_INTERVAL = timedelta(hours=6)
MAX_PER_RUN = 60
MAX_FAILURES = 3  # in a row, then try again next time
MAX_REWARD_PAGES = 30
CHOICE_SECONDS = 600
RETRY_SETUP = timedelta(hours=1)  # when Lidl answers, but not with coupons
REPORT_AFTER = timedelta(hours=24)


def language_for(country: str, preferred: str) -> str:
    """Return the preferred language if Lidl has it in this country."""
    languages = COUNTRIES[country]
    preferred = preferred.split("-")[0].lower()
    return preferred if preferred in languages else languages[0]


def locale_of(data: Mapping[str, Any]) -> tuple[str, str]:
    """Return country and language of an entry. Before 0.2.0 it was always NL."""
    country = data.get(CONF_COUNTRY, DEFAULT_COUNTRY)
    return country, data.get(CONF_LANGUAGE, COUNTRIES[country][0])
