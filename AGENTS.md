# Lidl Coupons

Home Assistant integration (domain `lidl_coupons`) that activates Lidl Plus store coupons and optionally reads
receipts. Unofficial. Only the Netherlands is tested; other countries are experimental. This repository is **public**.

## Rules

- **Never ask for or handle a Lidl username or password.** Sign-in happens on Lidl's own site (OAuth with PKCE); the
  integration only receives the one-time callback address.
- **Never print, log or commit** tokens, callback addresses, receipts or other personal data. Tests use made-up data.
- **Keep permissions minimal.** The scope is `openid offline_access lpapis`; do not add `profile` or `lpprofile`.
- **Only contact hosts in `ALLOWED_HOSTS`** (`api.py`), over https and without following redirects. A new host also
  goes in the privacy section of the README.
- **Receipts stay opt-in**, and payment details, barcodes and addresses are not kept.
- **Be gentle with Lidl:** stop on 401, 403 and 429, and keep the pause between activations.
- When unsure whether a coupon can be activated, leave it alone.
- Everything works with one click and is also usable in the user's own automations (switches, button, sensors).
- No extra Python requirements without a good reason.

## Files in `custom_components/lidl_coupons/`

- `api.py`: sign-in and requests. `rules.py`: which coupons can be activated. `receipts.py`: receipt parser.
- `coordinator.py`: refresh every 6 hours, activation, receipts. A receipt problem must never stop the coupons.
  Problems that last a day become a repair message, because the tests cannot see changes at Lidl.
- `config_flow.py`: country, sign-in and signing in again. `sensor.py`, `switch.py`, `button.py`: entities.
- Texts: keep `strings.json` and `translations/en.json` the same, and update `translations/nl.json` too.

## What we know about the Lidl interface

- The refresh token changes on every use, so save the new one at once and never share one between two programs.
- Right after sign-in a refresh can briefly give `invalid_grant`; the client retries once.
- `isSpecial` is only a label. `AssignablePromotion` without `groups` is a personal coupon and can be activated.
- Without the `Segment-Ids` header personal coupons are missing.
- Receipt times end in `+00:00` but are local store time.
- Receipt articles come from HTML; one line is split over several spans with the same id. Discount lines ("Lidl Plus
  korting", "In prijs verlaagd") belong to the article above. Articles are only shown if they add up to the total.
- Sign-in cannot be made fully automatic without a browser extension: the redirect address belongs to the phone app, and
  Lidl refuses device-code sign-in for this client (`unauthorized_client`, checked 2026-12-22).
- Entries made before 0.2.0 have no country; they mean NL.

## Tests

Nothing in the tests contacts Lidl. Python 3.14 is needed.

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python pytest-homeassistant-custom-component
# The test plugin needs the habluetooth version that Home Assistant pins:
uv pip install --python .venv/bin/python "$(grep -h '^habluetooth==' .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt)"
.venv/bin/python -m pytest -q
```

GitHub runs the tests, hassfest and the HACS check on every push and every week, always with the newest Home
Assistant test package. Low maintenance is a goal: there are no dependencies, so no Renovate or Dependabot. For a release: raise `version` in
`manifest.json`, push, wait for green, then `gh release create vX.Y.Z --generate-notes`. Users only get released versions.

Keep the README short and in plain English: install, what you get, privacy.
