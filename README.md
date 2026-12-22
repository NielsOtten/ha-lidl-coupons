<img src="custom_components/lidl_coupons/brand/icon.png" alt="" width="80">

# Lidl Coupons for Home Assistant

[![Release](https://img.shields.io/github/v/release/NielsOtten/ha-lidl-coupons)](https://github.com/NielsOtten/ha-lidl-coupons/releases)
[![Tests](https://github.com/NielsOtten/ha-lidl-coupons/actions/workflows/validate.yml/badge.svg)](https://github.com/NielsOtten/ha-lidl-coupons/actions/workflows/validate.yml)

Activates your Lidl Plus store coupons automatically. If you want, it also shows your receipts, your Lidl points,
your Lidl Plus card, the leaflets and the weekly offers of your store.
**You never enter your Lidl password in Home Assistant.**

Unofficial and not connected to Lidl. Tested in the Netherlands; other Lidl Plus countries are experimental.

## Install

1. Open this repository in the Marketplace (or HACS) and install it.

   [![Open in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=NielsOtten&repository=ha-lidl-coupons&category=integration)
2. Restart Home Assistant.
3. Add the integration.

   [![Add the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lidl_coupons)

With HACS you can also add `https://github.com/NielsOtten/ha-lidl-coupons` as a custom repository of type *Integration*.

Do you use an AI agent? Give it [these instructions](docs/agent-setup.md).

### Sign in

You do this once, on a computer. Choose **With a bookmark** and follow the page that opens:

1. Drag the button to your bookmarks bar. If that does not work, copy its link and use it as the address of a new
   bookmark.
2. Open Lidl's website and click the bookmark. If Lidl asks you to sign in, do so and click the bookmark again.

That is all. The bookmark only passes on a one-time code; it does not read your password. You can delete it afterwards.

<details>
<summary>Does the bookmark not work?</summary>

Choose **Copy an address yourself**. The address is meant for the phone app, so your browser cannot open it.

1. Open an empty browser tab, press F12, choose **Network** and tick **Preserve log**.
2. In that tab, open the sign-in link that Home Assistant shows, and sign in. The page then seems to do nothing.
3. Find the last request whose response headers have a `Location` that starts with `com.lidlplus.app://callback`.
4. Copy that address, or simply all response headers, into Home Assistant. It picks out the address itself.

The address works once. Do not share it: response headers can also contain your Lidl cookies.
</details>

## What you get

| Name | What it does |
| --- | --- |
| **Activate automatically** | Switch, on by default. Checks for new coupons every 6 hours |
| **Activate coupons** | Button to do it now |
| **Active coupons**, **Available coupons** | How many, which, and until when |
| **Coupons** | To-do list: tick a coupon to activate it, untick it to turn it off |
| **Fetch receipts** | Switch, off by default |
| **Last receipt** | Total, date, store, discount and articles |
| **Spent this month**, **Lidl Plus savings this month** | Totals from your receipts |
| **Fetch points** | Switch, off by default |
| **Points** | Your balance, points on their way, and points about to expire |
| **Available rewards** | How many you can get now, with the full list and prices in points |
| **Fetch offers** | Switch, off by default |
| **Offers** | How many are valid now, with the full list: price, old price, discount, dates and picture |
| **Fetch leaflets** | Switch, off by default |
| **Leaflets** | How many there are, with dates and a link to each |
| **Fetch Lidl Plus card** | Switch, off by default |
| **Lidl Plus card** | Your card as a QR code, to scan at the checkout. Not tried at a real checkout yet |
| **Reward** and **Exchange points for the reward** | Only if you allow it, see below |

A coupon that you turn off here stays off, also when coupons are activated automatically, until you tick it again.
Coupons for other stores, for the web shop, or that need a choice in the app are left alone.
Articles on a receipt are only shown if they add up to the total.

If Lidl changes something and something stops working for a day, Home Assistant shows a repair message.

### Your store

Offers come from the store of your latest receipt. For another store, choose **Configure** on the integration.

### Exchanging points

This is off by default. To use it, choose **Configure** on the integration and turn on *Allow exchanging points*. You then
get a list of rewards and a button.

Choosing a reward costs nothing. **Pressing the button spends your points at once, without asking again.** Lidl then gives you a coupon that is valid
for 14 days; if you do not use it in time, the points are gone. A choice is forgotten after 10 minutes, and nothing is
exchanged if the price changed. The integration never exchanges points by itself.

This part was built from public descriptions of the app and has not been confirmed with a real exchange yet.

### See the offers on your dashboard

The sensors hold the full lists. To see the offers with pictures, add a **Markdown** card to a dashboard, choose *Show code
editor* and paste this. Nothing else has to be installed.

```yaml
type: markdown
title: Lidl
content: |
  | | | |
  | --- | --- | --- |
  {% for o in state_attr('sensor.lidl_coupons_offers', 'offers') | default([], true) | sort(attribute='until') -%}
  | <img src="{{ o.image }}" width="70"> | **{{ o.name }}**<br>{{ o.discount or '' }} | {{ o.price | default('', true) | replace('*', '') }} {{ o.unit or '' }}<br>until {{ (o.until | as_datetime | as_local).strftime('%d-%m') }} |
  {% endfor %}
```

Use the name of your own offers sensor in the third line of the content.

The leaflets work the same way:

```yaml
type: markdown
title: Lidl leaflets
content: |
  {% for l in state_attr('sensor.lidl_coupons_leaflets', 'leaflets') | default([], true) -%}
  - [{{ l.name }}]({{ l.url }}) ({{ l.title }})
  {% endfor %}
```

## Automatic, or your own automation

**One click:** leave *Activate automatically* on. There is nothing else to set up.

**Your own automation:** turn that switch off and press the button when you like, for example when you arrive at the
store:

```yaml
triggers:
  - trigger: zone
    entity_id: person.you
    zone: zone.lidl
    event: enter
actions:
  - action: button.press
    target:
      entity_id: button.lidl_coupons_activate_coupons
```

For a fixed shopping day, use this trigger instead:

```yaml
triggers:
  - trigger: time
    at: "08:00:00"
    weekday: wed
```

Entity names follow the language of your Home Assistant, so pick yours from the list. You can also use the sensors as a
trigger, for example to get a message when there are new coupons or a new receipt.

A message when something you like is on offer:

```yaml
triggers:
  - trigger: template
    value_template: >
      {{ state_attr('sensor.lidl_coupons_offers', 'offers') | default([], true)
         | selectattr('name', 'search', 'coffee', ignorecase=true) | list | count > 0 }}
actions:
  - action: notify.notify
    data:
      message: Coffee is on offer at Lidl
```

## Privacy

- Home Assistant gets a one-time code, never your username or password.
- It does not ask Lidl for your profile. The permission it does need covers coupons, receipts, points and your card number.
- It only contacts Lidl: `accounts.lidl.com`, `mypoints.lidl.com`, and `brochures`, `coupons`, `offers`, `profile`,
  `segments`, `stores` and `tickets.lidlplus.com`. Pictures of offers and leaflets load from Lidl if you show them on a dashboard.
- Offers, leaflets and stores are public and are read without your account. Without a chosen store, your account is used to look up
  the store of your latest receipt.
- The sign-in token is stored unencrypted in Home Assistant and its backups, as with other integrations.
- Receipts, points, offers, leaflets and your card are only fetched if you turn them on. Points also need the store of your newest receipt.
- Everyone who can use your Home Assistant can see the card, and could collect points or use coupons with it. The number is
  only in the picture and in memory, not in the history or in diagnostics.
- Payment details and barcodes on receipts are not kept. Amounts go into the Home Assistant history; names of coupons
  and articles do not.

## Good to know

This uses the private interface of the Lidl Plus app. Lidl can change it at any time. Automated use may be against
Lidl's terms and could get your account blocked.

Does it work in your country, or not? Something wrong? [Open an issue](https://github.com/NielsOtten/ha-lidl-coupons/issues), but never post a callback
address, token or receipt. **Download diagnostics** in the menu of the integration is safe to add: it only has settings
and counts.

Thanks to [Przemko92/home-assistant-lidlplus](https://github.com/Przemko92/home-assistant-lidlplus), [hakimarun/lidl-plus-api](https://github.com/hakimarun/lidl-plus-api),
[FaserF/ha-grocery-deals](https://github.com/FaserF/ha-grocery-deals) and other public
projects for working out the interface. MIT licence.
