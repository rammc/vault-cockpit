"""The connection between Claude Code and this vault.

Claude Code keeps its own list of MCP servers. The cockpit only asks its command line about the entry
`vault-cockpit`, and adds that entry when the owner says so. No model is called for any of this.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .actions import Invalid

NAME = "vault-cockpit"
START = {"inbox": {"en": "Work through the vault cockpit inbox.", "de": "Arbeite die Cockpit-Inbox ab."},
         "tidy": {"en": "Look through the structure of this vault with the vault cockpit and suggest what to tidy up.",
                  "de": "Sieh dir mit dem Vault Cockpit die Struktur dieses Vaults an und schlage vor, was sich aufräumen lässt."}}


def command(cfg):
    """How Claude Code can start this copy of the cockpit for this vault."""
    own = os.environ.get("VAULT_COCKPIT_COMMAND") or shutil.which(NAME)
    return ([own] if own else [sys.executable, "-m", "vault_cockpit"]) + ["--vault", str(cfg.vault), "mcp"]


def _claude(cfg, *args, timeout=30):
    exe = shutil.which("claude")
    if not exe:
        raise Invalid("Claude Code was not found on this computer")
    try:
        r = subprocess.run([exe, "mcp", *args], cwd=cfg.vault, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Invalid("Claude Code did not answer in time")
    return r.returncode, r.stdout + r.stderr


def _field(text, name):
    m = re.search(rf"^\s*{name}:[ \t]*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def status(cfg):
    """`state` is one of missing, none, connected, failed, elsewhere (another vault) and unchecked."""
    own = command(cfg)
    out = {"state": "missing", "add": shlex.join(["claude", "mcp", "add", NAME, "--", *own]), "can_open": sys.platform == "darwin",
           "own": True, "command": "", "detail": ""}
    if not shutil.which("claude"):
        return out
    code, text = _claude(cfg, "get", NAME)
    if code:
        known = "no mcp server" in text.lower()
        return dict(out, state="none" if known else "unchecked", detail="" if known else text.strip()[-300:])
    says, args = _field(text, "Status"), _field(text, "Args")
    out.update(command=_field(text, "Command"), scope=_field(text, "Scope").split(" ")[0].lower(), detail=_field(text, "Issue"))
    out["own"] = f"{out['command']} {args}".strip() == " ".join(own)
    if "--vault" in args and str(cfg.vault) not in args:
        state = "elsewhere"
    elif "failed" in says.lower():
        state = "failed"
    elif re.search(r"(?<!not )\bconnected\b", says, re.I):
        state = "connected"
    else:
        state, out["detail"] = "unchecked", says
    return dict(out, state=state)


def _starts(cfg, cmd):
    """Whether the command really answers as an MCP server, before anything is changed."""
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": NAME, "version": "0"}}}
    try:
        r = subprocess.run(cmd, cwd=cfg.vault, input=json.dumps(hello) + "\n", capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
        return json.loads(r.stdout.splitlines()[0])["result"]["serverInfo"]["name"] == NAME
    except (OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired):
        return False


def connect(cfg):
    if cfg.readonly:
        raise Invalid("confirm the settings of this vault first")
    now = status(cfg)
    if now["state"] == "missing":
        raise Invalid("Claude Code was not found on this computer")
    if now["state"] == "connected" and now["own"]:
        return now
    cmd = command(cfg)
    if not _starts(cfg, cmd):
        raise Invalid(f"the cockpit could not be started with: {shlex.join(cmd)}")
    if now.get("scope") == "local":  # an entry for all projects stays; the one for this vault goes first
        _claude(cfg, "remove", NAME, "-s", "local")
    code, text = _claude(cfg, "add", NAME, "-s", "local", "--", *cmd)
    if code:
        raise Invalid(text.strip()[-300:] or "Claude Code did not accept the entry")
    return status(cfg)


def open_claude(cfg, lang="en", task="inbox"):
    """Open a terminal window with Claude Code in the vault, starting on one of the fixed tasks."""
    say = START.get(task, START["inbox"])
    exe = shutil.which("claude")
    if sys.platform != "darwin" or not exe:
        raise Invalid("Claude Code can only be opened from here on a Mac that has it")
    fd, name = tempfile.mkstemp(prefix="vault-cockpit-", suffix=".command")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"#!/bin/sh\nrm -f \"$0\"\nexport PATH={shlex.quote(os.environ.get('PATH', ''))}\n"
                f"cd {shlex.quote(str(cfg.vault))} || exit 1\nclear\nexec {shlex.quote(exe)} {shlex.quote(say.get(lang, say['en']))}\n")
    os.chmod(name, 0o700)
    if subprocess.run(["open", name], capture_output=True).returncode:
        Path(name).unlink(missing_ok=True)
        raise Invalid("the terminal could not be opened")
    return {"opened": True}
