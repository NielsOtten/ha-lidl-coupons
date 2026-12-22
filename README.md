<img src="custom_components/lidl_coupons/brand/icon.png" alt="" width="80">

# Lidl Coupons for Home Assistant

Activates your Lidl Plus store coupons automatically, and reads your receipts if you want.
**You never enter your Lidl password in Home Assistant.**

Unofficial and not connected to Lidl. Netherlands only.

## Install

1. [Open this repository in your Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=NielsOtten&repository=ha-lidl-coupons&category=integration)
   and install it. With HACS: add `https://github.com/NielsOtten/ha-lidl-coupons` as a custom repository of type
   *Integration*.
2. Restart Home Assistant.
3. [Add the integration](https://my.home-assistant.io/redirect/config_flow_start/?domain=lidl_coupons).

### Sign in

You sign in on Lidl's own site and give Home Assistant the address it sends you to afterwards. Use a computer:

1. Open an empty browser tab, press F12, choose **Network** and tick **Preserve log**.
2. In that tab, open the sign-in link that Home Assistant shows, and sign in. The page then seems to do nothing.
3. In the list, find the last request with a `Location` that starts with `com.lidlplus.app://callback`.
4. Copy that whole address into Home Assistant.

The address works once. Do not share it.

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

Something wrong? [Open an issue](https://github.com/NielsOtten/ha-lidl-coupons/issues), but never post a callback
address, token or receipt.

Thanks to [Przemko92/home-assistant-lidlplus](https://github.com/Przemko92/home-assistant-lidlplus) and other public
projects for working out the interface. MIT licence.
