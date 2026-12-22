# Setting this up with an AI agent

For an agent that installs Lidl Coupons for someone. You need a Home Assistant access token with administrator rights.
The person only has to sign in at Lidl, once, on a computer.

## Rules

- **Never ask for the Lidl username, password, callback address or a token.** The person signs in on Lidl's own site.
- Ask before you restart Home Assistant.
- Never turn on *Allow exchanging points* (`exchange`) yourself, and never press **Exchange points for the reward**: it
  spends real points.
- Never copy a sign-in token from another program. Lidl replaces it on every use, so sharing one breaks both.

## 1. Install

In the Marketplace, over the WebSocket API:

1. `{"type": "marketplace/repositories/add", "repository": "NielsOtten/ha-lidl-coupons", "category": "integration"}`
2. `{"type": "marketplace/repositories/list"}` and find the `id` of `NielsOtten/ha-lidl-coupons`
3. `{"type": "marketplace/repository/install", "repository": "<id>"}`

Older HACS versions use other names. Without either, copy `custom_components/lidl_coupons` from the latest release to
`/config/custom_components/`.

Then restart Home Assistant and wait until `GET /api/config` says `"state": "RUNNING"`. Reloading is not enough.

## 2. Connect

Send all requests to `/api/config/config_entries/flow` with the header `HA-Frontend-Base: <address>`, the address at which
the person's browser reaches Home Assistant. Without it you get a path instead of a full address.

1. `POST /api/config/config_entries/flow` with `{"handler": "lidl_coupons"}`. Remember the `flow_id`.
2. `POST …/flow/<flow_id>` with `{"country": "NL"}` (the country of the Lidl Plus account).
3. `POST …/flow/<flow_id>` with `{"next_step_id": "bookmark"}`. The answer has a `url`.
4. Give that `url` to the person. The page explains the three steps. In some browsers the button cannot be
   dragged; then the person copies its link and pastes it as the address (URL, not the name) of a new bookmark.
5. When the person is done, `POST …/flow/<flow_id>` with `{}`. `create_entry` means connected. `external` means that the
   person is not done yet. On `abort`, start again at 1.

Do not restart Home Assistant in between: that ends the sign-in.

## 3. Settings

| Wish | How |
| --- | --- |
| Activate by itself | On by default, nothing to do |
| Activate only at a chosen moment | Turn off the switch `auto_activate`, press the button `activate` in an automation |
| One coupon on or off | `todo.update_item` on the list `coupons`, status `completed` or `needs_action` |
| Receipts, points, offers, leaflets, card | Turn on the switches `receipts`, `points`, `offers`, `leaflets`, `card`. Ask first: they are off for privacy |
| Offers of another store | Options flow of the integration, field `store` (such as `NL0001`); keep `exchange` as it is |

Entity names follow the language of Home Assistant. Find them in the entity registry by platform `lidl_coupons`; the
`unique_id` ends in the names used above.

## 4. Check

The sensors with a `unique_id` ending in `active` and `available` have a number. Coupons can take a minute to activate
after connecting. For problems, look for `lidl_coupons` in the log and download the diagnostics of the integration.
