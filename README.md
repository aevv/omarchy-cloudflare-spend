# Cloudflare Spend for Omarchy

An Omarchy bar widget and panel showing what your Cloudflare account is spending this billing period, where that is heading, and how much of your plan's allowances you have used.

This is an independent plugin. It isn't affiliated with or endorsed by Cloudflare.

![The panel, with invented figures](preview.png)

## What it shows

- Spend so far this period and a projection to the end of it. On Workers Free, how close you are to a daily limit instead. On contracts, usage only, as those prices aren't public.
- Usage against the included amounts for Workers and Pages Functions, R2, D1, KV, Durable Objects, Queues, Workflows, Workers AI, Vectorize, Browser Run, Images transformations, Pipelines, Stream, Realtime, Email Sending, Containers and Builds, plus traffic for your domains.
- Usage alone for Hyperdrive and Analytics Engine, which cost nothing extra today. On Workers Free, Hyperdrive also shows its daily limit.
- Requests per day and errors this period: for your Workers, or for your domains if you don't use Workers.
- What your plans cost, including paid plans for domains.
- Only what you use: a product without usage, stored data or spend this period is left out.
- The amount in the bar turns red (on a vertical bar, the icon) when a product passes 80% of an allowance or spend alert, or when many requests are failing.

## Requirements

- Omarchy with plugin support
- Python 3 at `/usr/bin/python3`. No Python packages are needed.
- Cloudflare's [`cf` CLI](https://developers.cloudflare.com/), on the PATH of your login shell. Check with `bash -lc 'command -v cf'`.
- A Cloudflare login. The panel's **Sign in** button runs `cf auth login` in a terminal. See [Logins](#logins) for what each kind can show.

## Install

```sh
omarchy plugin add https://github.com/aevv/omarchy-cloudflare-spend --enable
```

## Remove

```sh
omarchy plugin remove aevv.cloudflare-spend
```

Two small files stay behind, and can be deleted:

- `~/.cache/aevv.cloudflare-spend/names.json` (or under `$XDG_CACHE_HOME`): names and IDs of your resources
- `~/.local/state/omarchy/aevv.cloudflare-spend.json`: which products are open in the panel

Your `cf` login is not touched.

## Settings

| Setting | Default | |
|---|---|---|
| Refresh Cloudflare in the background | on | Off: only when you open the panel or press refresh |
| Refresh interval | 300 seconds | 60 to 3600 |
| Workers plan | `auto` | Or `free`, `paid`, `enterprise` |
| Account ID | first account | Set by the picker in the panel, which saves it in `shell.json` |
| cf auth profile | default | For a named `cf` profile |

Middle-click the widget to refresh. In the panel, the arrow keys move between products and open them, and `a` switches account.

## Logins

`cf` decides how your login is stored, and this plugin doesn't change that.

- **In the system keyring**, `cf`'s default where one is available: the plugin never sees your token. Every query goes through `cf sql query`, which can't read Builds, Containers, Vectorize, Browser Run, Images transformations, Pipelines, Stream, Email Sending or Analytics Engine, R2 reads and writes separately, Durable Objects active time, rows and storage, or how much domain traffic was cached. It also leaves out older days, for some products after about two weeks, so later in a billing period usage and estimated spend can be too low. The panel says so, and pointing at that line explains it. To see everything, sign in with `cf auth login --force --no-use-keyring`, which keeps the login in a file on your computer without encryption.
- **In `cf`'s own login file, or as `CLOUDFLARE_API_TOKEN`**: everything listed above. The plugin reads the token to query Cloudflare's GraphQL Analytics API, which `cf` has no command for.

## How the figures work

Where your account has spend policies for Workers and Durable Objects, their spend is Cloudflare's own running balance. Everything else is an estimate: usage times list price, past the included amount. Projections assume the rest of the period goes like the part so far. Prices are written into the plugin and were checked on 2026-12-22, or 2026-12-30 for Workflows, Vectorize, Browser Run, Images transformations, Pipelines, Stream, Realtime, Email Sending and Durable Objects key-value storage, so they can fall behind.

Not counted: products not listed above, container network egress, extra concurrent browsers in Browser Run, Workflows and Stream storage, images stored in or delivered by Images, per-item fees such as extra databases, taxes and discounts. Plan fees are shown separately. The invoice is what counts.

If your login isn't allowed to read a product, its section says "no permission" and the rest still works. If it can't read the account's subscriptions, no prices are shown unless you set the plan yourself.

KV, Queues, Workers AI, Vectorize, Browser Run, Images transformations, Pipelines, Stream, Realtime, Email Sending, Hyperdrive, Pages Functions, Durable Objects key-value storage and R2 Infrequent Access have been tested with invented data only, as have accounts with several logins. Reports from people who use them are welcome.

## Network, files and privacy

- With a login file or API token, usage queries go to `https://api.cloudflare.com/client/v4/graphql` with your `cf` token. With a login in the system keyring they go through `cf`. Redirects are refused, so the token goes nowhere else.
- Everything else is asked through `cf`, which makes its own requests: login status, accounts, subscriptions, spend policies, and lists of your resources and zones. All of it is read-only, though `cf` may renew its login.
- Clicking a row opens `https://dash.cloudflare.com/` in your browser.
- By default it refreshes every five minutes, or every 30 seconds while signed out. Resource names are asked for only for products in use, and reused for an hour.
- It reads `cf`'s login file in `~/.config/cloudflare/config` (or under `$XDG_CONFIG_HOME`) unless the login is in the system keyring, the current theme's `colors.toml`, and the two files listed under Remove, which are the only ones it writes itself.

See [the security review](SECURITY-REVIEW.md) for more.

## How the plugin selects cf

Each refresh and sign-in uses a Bash login shell so tools installed through mise are available. The collector resolves the first executable named `cf` on PATH to an absolute path. It runs `cf --help` and looks for “Cloudflare CLI” before using that path for authentication or account commands. The help check omits environment variables beginning with `CF_` or `CLOUDFLARE_`.

This catches unrelated tools with the same name. Running help still executes the program with your user permissions. Only use a trusted CLI installation, login shell and PATH. A malicious program could imitate the expected output. A future CLI release that changes its help text may require a plugin update.

## Development

```sh
python3 -I tests/test_collect.py
node tests/test_format.js
python3 -I tests/test_service.py      # needs an Omarchy session
tests/sample > /tmp/report.json       # an invented report
tests/look /tmp/report.json out.png   # draws the panel from it
tests/deploy                          # copies this folder into Omarchy
```

## Licence

[MIT](LICENSE)
