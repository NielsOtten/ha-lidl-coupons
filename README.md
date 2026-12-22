<img src="custom_components/lidl_coupons/brand/icon.png" alt="" width="80">

# Lidl Coupons for Home Assistant

Activates your Lidl Plus store coupons automatically, and reads your receipts if you want.
**You never enter your Lidl password in Home Assistant.**

Unofficial and not connected to Lidl. Tested in the Netherlands; other Lidl Plus countries are experimental.

## Install

1. [Open this repository in your Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=NielsOtten&repository=ha-lidl-coupons&category=integration)
   and install it. With HACS: add `https://github.com/NielsOtten/ha-lidl-coupons` as a custom repository of type
   *Integration*.
2. Restart Home Assistant.
3. [Add the integration](https://my.home-assistant.io/redirect/config_flow_start/?domain=lidl_coupons).

### Sign in

You do this once, on a computer. Choose **With a bookmark** and follow the page that opens:

1. Drag the button to your bookmarks bar.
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
| **Active coupons**, **Available coupons** | How many, and which |
| **Fetch receipts** | Switch, off by default |
| **Last receipt** | Total, date, store, discount and articles |
| **Spent this month**, **Lidl Plus savings this month** | Totals from your receipts |

Coupons for other stores, for the web shop, or that need a choice in the app are left alone.
Articles on a receipt are only shown if they add up to the total.

If Lidl changes something and coupons or receipts stop working for a day, Home Assistant shows a repair message.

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

Entity names follow the language of your Home Assistant, so pick yours from the list. You can also use the sensors as a
trigger, for example to get a message when there are new coupons or a new receipt.

## Privacy

- Home Assistant gets a one-time code, never your username or password.
- It does not ask Lidl for your profile. The permission it does need covers both coupons and receipts.
- It only contacts Lidl: `accounts.lidl.com`, and `coupons`, `segments` and `tickets.lidlplus.com`.
- The sign-in token is stored unencrypted in Home Assistant and its backups, as with other integrations.
- Payment details and barcodes on receipts are not kept. Amounts go into the Home Assistant history; names of coupons
  and articles do not.

## Good to know

This uses the private interface of the Lidl Plus app. Lidl can change it at any time. Automated use may be against
Lidl's terms and could get your account blocked.

Does it work in your country, or not? Something wrong? [Open an issue](https://github.com/NielsOtten/ha-lidl-coupons/issues), but never post a callback
address, token or receipt.

Thanks to [Przemko92/home-assistant-lidlplus](https://github.com/Przemko92/home-assistant-lidlplus) and other public
projects for working out the interface. MIT licence.
