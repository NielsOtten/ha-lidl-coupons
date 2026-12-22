# Lidl Coupons for Home Assistant

Switches on your Lidl Plus store coupons, so the discount is ready when you scan your card. If you want, it also
reads your receipts.
Unofficial, not connected to Lidl. Made for and tested in the **Netherlands** only.

*Nederlands: zet je Lidl Plus-winkelcoupons vanzelf aan. Je logt in op de site van Lidl zelf; Home Assistant
vraagt nooit om je gebruikersnaam of wachtwoord.*

## Privacy

- **No username or password.** You sign in on Lidl's own site. Home Assistant only receives a one-time code.
- **As few permissions as possible.** It does not request the `profile` and `lpprofile` permissions, and it does not
  read your name or card. Lidl's `lpapis` permission is broad, though: it covers both coupons and receipts.
- **Receipts are off by default.** Turn on *Fetch receipts* if you want them. Only the date, store name, amounts and
  articles are kept; payment details and barcodes are ignored. Turning it off drops them again. The articles are
  visible to everyone who can use your Home Assistant.
- **Only Lidl.** It contacts `accounts.lidl.com`, `coupons.lidlplus.com`, `segments.lidlplus.com` and, for
  receipts, `tickets.lidlplus.com`. No analytics.
- **What is stored:** one renewable token, in Home Assistant's own storage. Like all integrations it is not encrypted
  there and it is included in backups, so keep those private. Coupon and article names are not written to the
  history; the amounts are.
- Lidl does see which coupons you activate, just as with the app.

## Install

1. Marketplace or HACS → custom repositories → add this repository as an *integration*, and install it.
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **Lidl Coupons**.

### Finding the callback address

After signing in, Lidl sends the browser to an address that only the phone app can open, so the page seems to do
nothing. On a computer:

1. Open a new tab, open the developer tools (F12) → **Network**, and tick **Preserve log**.
2. Open the sign-in link from Home Assistant in that tab and sign in.
3. Find the last request, whose `Location` response header starts with `com.lidlplus.app://callback`.
4. Copy that whole address into Home Assistant. It works once and only for a short time; do not share it.

## What you get

| Entity | What it does |
| --- | --- |
| Active coupons | Number of coupons that are on, with their names |
| Available coupons | Number that can still be switched on |
| Activate coupons | Button: switch on everything now |
| Activate automatically | Switch, on by default: checks every 6 hours |
| Fetch receipts | Switch, off by default |
| Last receipt | Total, with date, store, discount and articles |
| Spent this month | Total of this month's receipts |
| Lidl Plus savings this month | Lidl Plus discount on those receipts |

Coupons for other stores, the web shop, or that need a choice in the app are left alone.

## Good to know

This uses the private interface of the Lidl Plus app. Lidl can change it at any time, and automated use may be
against its terms, with a blocked account as possible result. If Lidl refuses a request, the integration stops.

## Credits

The interface was worked out with the help of
[Przemko92/home-assistant-lidlplus](https://github.com/Przemko92/home-assistant-lidlplus) (MIT) and other public
projects. This code was written separately. MIT licence.
