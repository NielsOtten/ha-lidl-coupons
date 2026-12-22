"""Constants for Lidl Coupons."""

from datetime import timedelta

DOMAIN = "lidl_coupons"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_AUTO_ACTIVATE = "auto_activate"
CONF_RECEIPTS = "receipts"
CONF_CALLBACK = "callback_url"

COUNTRY = "NL"
LANGUAGE = "nl"
UPDATE_INTERVAL = timedelta(hours=6)
MAX_PER_RUN = 60
