# Cloudflare Spend local security review

First reviewed 2026-12-22. Reviewed again 2026-12-30, covering every change since: logins in the system keyring, queries through `cf sql`, ten more products and the panel's tooltip. This is the author's own review, made with an AI assistant. It does not establish marketplace approval.

## Findings addressed

2026-12-30:

- **Which login file is read.** When cf described a login in words the collector didn't know, it fell back to `default.json`. That could have been an old login, left from before cf moved it to the system keyring. The token is now read only from the exact file cf names, inside cf's own folder. Anything else stops with an error.
- **Keyring logins.** cf's wording for these wasn't recognised, so the collector looked for a login file instead. They are now recognised, and the collector neither reads nor asks for their token.

2026-12-22:

- **Account isolation.** A change in the default account could reuse the previous account's failed product sections and Workers charts. Reuse now requires matching account IDs. An unavailable explicit account or invalid profile stops collection. Sign-out clears the in-memory report and account list, including when a single analytics query returns HTTP 401.
- **Diagnostic privacy.** The collector previously copied CLI output, GraphQL error messages and exception details into reports. These could include secrets or private identifiers. It now returns controlled messages. Tests use a fake token to check this boundary. No actual token disclosure was observed.
- **Login files.** The collector rejects OAuth files readable or writable by the group or others. Use mode 0600. This check applies to the collector's own read. The external cf CLI manages its own credentials and may read them first.
- **Request limits.** Cached zone lists now undergo ID and count checks before analytics queries. Paginated CLI results are capped per page.
- **Local tools.** The installer rejects a symlink at the plugin directory and replaces linked destination files without writing through them. The preview helper now passes options as environment data instead of inserting them into QML code.

## Checked without findings on 2026-12-30

- **Queries through `cf sql`.** Each is assembled from fixed text, an account ID that must be 32 hexadecimal digits, and dates the collector formats itself. No resource name or setting goes into one. They are passed to cf as an argument, not through a shell. Other users of the computer may see the account ID in the process list while a query runs.
- **Resource lists.** Lists of Hyperdrive configurations and Pipelines sinks can hold hostnames, user names or credentials. Only names, IDs and similar labels are kept or cached, and a test checks this. The full reply is held in memory while it is read.
- **Text in the panel.** Names from Cloudflare are shortened, stripped of control characters and shown as plain text. The tooltip is plain text too, and only shows a command: nothing runs it.
- **Request volume.** One refresh sends at most 37 GraphQL queries, before retries. At the shortest interval that is 185 in five minutes, under Cloudflare's limit of 300.

## Data access and remaining trust assumptions

Background refresh defaults to every five minutes, or every 30 seconds while signed out. Disable **Refresh Cloudflare in the background** to stop polling. Opening the panel and pressing refresh still request data. An in-flight request can finish after polling is disabled.

Before refresh or sign-in, the collector checks the resolved executable once with `cf --help` and reuses its absolute path for that run. This catches naming conflicts. It still executes the program and cannot authenticate its origin.

The plugin runs in the Omarchy shell. It trusts login shell startup files, PATH, cf, the user's configuration directories and their parent directories. The collector runs cf from the home directory for authentication status, accounts, subscriptions, spend policies, resource lists and, for keyring logins, analytics queries. The CLI may refresh credentials. Sign-in opens a terminal on request.

For a login that isn't in the system keyring, the collector uses the Cloudflare API token when identified by cf, or reads the OAuth login cf names under `$XDG_CONFIG_HOME/cloudflare/config` (default `~/.config/cloudflare/config`). It sends authenticated queries to `https://api.cloudflare.com/client/v4/graphql` with redirects disabled. Environment proxy settings apply. Dashboard links open under `https://dash.cloudflare.com/`. The CLI's own network behavior is outside this review.

To show more data, the panel and README tell people with a keyring login how to sign in without it. That stores the login unencrypted, which both of them say. The plugin never makes that change itself.

The report can contain account and resource names, traffic and spend. Avoid sharing live reports or screenshots. Offline refreshes can retain previous figures. The plugin caches resource metadata by account ID, shared between profiles for that account. Cached names can survive sign-out and be reused after a failed listing. The one-hour refresh window is not a deletion deadline.

After removal, these files may remain and can be deleted if no longer needed.

- `$XDG_CACHE_HOME/aevv.cloudflare-spend/names.json` (default under `~/.cache`)
- `~/.local/state/omarchy/aevv.cloudflare-spend.json` for expanded sections

The collector also reads theme colors from `~/.local/state/omarchy/current/theme/colors.toml`. Omarchy stores widget settings, including the selected account ID and profile. Keep tokens out of widget settings.

## Verification

Run from the workspace root in an Omarchy session.

```sh
omarchy plugin validate .
python3 -I tests/test_collect.py
node tests/test_format.js
python3 -I tests/test_service.py
```

All passed on 2026-12-30. The collector suite uses fake credentials and local HTTP fixtures. The service test uses a temporary Quickshell configuration and fake collector.

The collector was also run against one real account. The wording of keyring logins was checked with a dummy login in cf 1.1.0 and 1.4.0, and the queries for them against the real account with that wording substituted. Not tested in this pass: named profiles, logins with several accounts, and logins with limited permissions.
