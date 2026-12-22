# Lidl Coupons

Home Assistant integration (domain `lidl_coupons`) that activates Lidl Plus store coupons and optionally reads
receipts. Unofficial. Only the Netherlands is tested; other countries are experimental. This repository is **public**.

## Rules

- **Never ask for or handle a Lidl username or password.** Sign-in happens on Lidl's own site (OAuth with PKCE); the
  integration only receives a one-time code. The bookmark must never read form fields, cookies or anything else.
- **Never print, log or commit** tokens, callback addresses, receipts or other personal data. Tests use made-up data.
- **Keep permissions minimal.** The scope is `openid offline_access lpapis`; do not add `profile` or `lpprofile`.
- **Only contact hosts in `ALLOWED_HOSTS`** (`api.py`), over https and without following redirects. A new host also
  goes in the privacy section of the README.
- **Receipts stay opt-in**, and payment details, barcodes and addresses are not kept.
- **Points stay opt-in, and are never exchanged automatically.** Without the option `exchange` (off by default) the list and
  the button do not exist. An exchange needs a choice and a press, checks the price
  first, and is never retried. Only show facts from Lidl: no calculated values such as what a point is worth.
- **Be gentle with Lidl:** stop on 401, 403 and 429, and keep the pause between activations. Stop after 3 failed activations
  in a row. Home Assistant retries a failed setup within minutes with a new coordinator, so what must survive that is in
  `hass.data` (`TROUBLE` in `coordinator.py`).
- **Errors only name the host**, never the path: it can hold the number of a receipt.
- When unsure whether a coupon can be activated, leave it alone.
- Everything works with one click and is also usable in the user's own automations (switches, button, sensors).
- **The card number is only in the picture**: never in a state, attribute, log or diagnostics.
- What the user turned off (`kept_off`) stays off, also with the button and after a restart.
- No extra Python requirements without a good reason. `pyqrcode` is one that
  Home Assistant itself uses; only give a minimum version.

## Files in `custom_components/lidl_coupons/`

- `api.py`: sign-in and requests. `rules.py`: which coupons can be activated. `receipts.py`: receipt parser.
  `points.py`: balance and rewards. `offers.py`: weekly offers. `leaflets.py`: leaflets. `diagnostics.py`: only settings and counts, never names,
  store or amounts.
- `coordinator.py`: refresh every 6 hours, activation, receipts. A receipt problem must never stop the coupons.
  Problems that last a day become a repair message, because the tests cannot see changes at Lidl.
- `web.py`: page with the sign-in bookmark, and the address that receives its code (both without login, so they only
  accept the random state of a running sign-in).
- `config_flow.py`: country, sign-in, signing in again, and the store for the offers. `sensor.py`, `switch.py`, `button.py`,
  `select.py`, `todo.py` (turn a coupon on or off), `image.py` (card as QR code): entities.
- Texts: keep `strings.json` and `translations/en.json` the same, and update `translations/nl.json` too.

## What we know about the Lidl interface

- The refresh token changes on every use, so save the new one at once and never share one between two programs.
- Right after sign-in a refresh can briefly give `invalid_grant`; the client retries once.
- `isSpecial` is only a label. `AssignablePromotion` without `groups` is a personal coupon and can be activated.
- Without the `Segment-Ids` header personal coupons are missing.
- Receipt times end in `+00:00` but are local store time.
- Receipt articles come from HTML; one line is split over several spans with the same id. Discount lines ("Lidl Plus
  korting", "In prijs verlaagd") belong to the article above. Articles are only shown if they add up to the total.
- The normal answer goes to the phone app's address, which a browser cannot open. With `response_mode=form_post` Lidl
  returns the same code in a web page. The bookmark (`web.py`) reads it with a same-origin request on
  `accounts.lidl.com`. Device-code sign-in is refused (`unauthorized_client`, checked 2026-12-22).
- Points (`mypoints.lidl.com`): the reward list is empty without `include=items`, has no names with `nl-NL` instead of
  `nl`, and starts at page 1. Its order is Lidl's own *Recommended*, so keep it. The exchange request has not been confirmed with a real exchange (2026-12-22).
- The frontend only opens an external step with an absolute address, hence `HA-Frontend-Base` in `web.py`.
- Offers, leaflets and stores are public: no token, only `Accept-Language`. Use `nl`; `nl-NL` gives English names. Worked for one
  store in each of the 30 countries (2026-12-22).
- In the browser Ardia the bookmark cannot be dragged, but it works when its link is pasted into a new bookmark
  (confirmed with a real sign-in, 2026-12-22).
- The card (`profile.lidlplus.com`) and turning a coupon off (`DELETE`) work with the minimal scope (confirmed on a real
  account, 2026-12-22). The QR code is only the card number; the app may add a part for paying or e-tickets.
- Entries made before 0.2.0 have no country; they mean NL.

## Tests

Nothing in the tests contacts Lidl. Python 3.14 is needed.

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python 'pytest-homeassistant[bluetooth]' pyqrcode
.venv/bin/python -m pytest -q
```

GitHub runs the tests, hassfest and the HACS check on every push to `main` and every week, always with the newest
Home Assistant. Low maintenance is a goal: the only dependency follows Home Assistant, so no Renovate or Dependabot.

**Release:** raise `version` in `manifest.json` and push to `main`. When all checks pass GitHub makes the release. A version
with a `b` in it (`1.0.0b1`) becomes a pre-release. Users only get released versions.

`docs/agent-setup.md` is for agents that install this for someone. Keep it in step with `config_flow.py`.

Keep the README short and in plain English: install, what you get, privacy.

## Ideas for later

Coupons from `home.lidlplus.com/api/v2/{country}/home/logged` (a POST with the store and `modules: promotions`), if they
turn out to give more than the list we have. Not tested.
