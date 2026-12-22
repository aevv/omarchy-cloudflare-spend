# Cloudflare Spend local security review

Reviewed 2026-12-22. This covers the local plugin, installer and test helpers. It does not establish marketplace approval. No Cloudflare account was queried for this review.

## Findings addressed

- **Account isolation.** A change in the default account could reuse the previous account's failed product sections and Workers charts. Reuse now requires matching account IDs. An unavailable explicit account or invalid profile stops collection. Sign-out clears the in-memory report and account list, including when a single analytics query returns HTTP 401.
- **Diagnostic privacy.** The collector previously copied CLI output, GraphQL error messages and exception details into reports. These could include secrets or private identifiers. It now returns controlled messages. Tests use a fake token to check this boundary. No actual token disclosure was observed.
- **Login files.** The collector rejects OAuth files readable or writable by the group or others. Use mode 0600. This check applies to the collector's own read. The external cf CLI manages its own credentials and may read them first.
- **Request limits.** Cached zone lists now undergo ID and count checks before analytics queries. Paginated CLI results are capped per page.
- **Local tools.** The installer rejects a symlink at the plugin directory and replaces linked destination files without writing through them. The preview helper now passes options as environment data instead of inserting them into QML code.

## Data access and remaining trust assumptions

Background refresh defaults to every five minutes, or every 30 seconds while signed out. Disable **Refresh Cloudflare in the background** to stop polling. Opening the panel and pressing refresh still request data. An in-flight request can finish after polling is disabled.

Before refresh or sign-in, the collector checks the resolved executable once with `cf --help` and reuses its absolute path for that run. This catches naming conflicts. It still executes the program and cannot authenticate its origin. The installed mise version (1.1.0) passed the local help check. Interactive sign-in was tested with a fake CLI only.

The plugin runs in the Omarchy shell. It trusts login shell startup files, PATH, cf, the user's configuration directories and their parent directories. The collector runs cf from the home directory for authentication status, accounts, subscriptions, spend policies and resource lists. The CLI may refresh credentials. Sign-in opens a terminal on request.

The collector uses the configured Cloudflare API token when identified by cf, or reads an OAuth login under `$XDG_CONFIG_HOME/cloudflare/config` (default `~/.config/cloudflare/config`). It sends authenticated queries to `https://api.cloudflare.com/client/v4/graphql` with redirects disabled. Environment proxy settings apply. Dashboard links open under `https://dash.cloudflare.com/`. The CLI's own network behavior is outside this review.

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

All passed locally. The collector suite uses fake credentials and local HTTP fixtures. The service test uses a temporary Quickshell configuration and fake collector. Separate manual checks covered installer symlinks and a synthetic preview with a quoted output filename. Live profile switching, real API permissions and the registry scanner were not tested in this pass.
