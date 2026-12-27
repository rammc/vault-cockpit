# Security

Vault Cockpit is a local tool. The web server binds to `127.0.0.1` only and
checks Host, Origin and a per-session token on every write. It is not meant to
be exposed on a network, behind a reverse proxy or on a shared machine.

The MCP server (`vault-cockpit mcp`) opens no port. It talks to the program that
started it and offers no tool to answer, close or decide. An agent that can also
edit files directly can still bypass it, so keep the vault in git.

A vault without a `cockpit.json` is only read until you confirm its settings.

The cockpit reads and writes files in the vault you point it at, and can run
the lint, index and ask commands configured in that vault's `cockpit.json`. The ask
command usually starts Claude, which sends vault content to its provider. It is
off by default and only runs after you start a vault check. Only
use it with vaults and configuration files you trust.

To report a vulnerability, open a private security advisory on GitHub
(Security → Report a vulnerability) instead of a public issue.
