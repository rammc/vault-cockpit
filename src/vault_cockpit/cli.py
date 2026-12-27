"""Command line: serve the cockpit, migrate an overview page, talk to Claude."""
import argparse
import json
import os
import shlex
import signal
import sys
import tempfile
from pathlib import Path

from . import __version__, actions, config, generate, init, knowledge, migrate, store
from .txn import CheckFailed, Transaction


def _vault(args):
    v = args.vault or os.environ.get("VAULT_COCKPIT_VAULT") or "."
    cfg = config.load(v)
    if not (cfg.vault / "cockpit.json").exists():
        cfg.readonly = True
        if args.cmd == "serve" and cfg.vault.is_dir():
            try:
                cfg = init.preview(v)
                if not args.app and any(cfg.path("wiki").glob("**/*.md")):
                    print("No cockpit.json yet: the vault is only read. The cockpit shows what it found and asks before it writes.")
            except RuntimeError as e:
                sys.exit(f"error: {e}")
    if getattr(args, "app", False) and cfg.readonly and cfg.vault.is_dir():
        return cfg  # an empty folder may become a vault
    if not cfg.path("wiki").is_dir():
        sys.exit(_no_wiki(cfg))
    return cfg


def _no_wiki(cfg):
    """Say what to do next instead of only what is missing."""
    if not cfg.vault.is_dir():
        return f"no folder at {cfg.vault}; pass the path of your vault with --vault"
    msg = f"no wiki folder at {cfg.path('wiki')}"
    if (cfg.vault / "cockpit.json").exists():
        return msg + "; check paths.wiki in cockpit.json"
    return (f"{msg}\n`vault-cockpit --vault {shlex.quote(str(cfg.vault))} init` reads your vault and proposes the settings.\n"
            "`vault-cockpit demo` shows the cockpit with a sample vault.")


def _init(vault, yes):
    proposal, found, hints = init.propose(vault)
    vault = config.load(vault).vault
    print(f"Vault: {vault}\n")
    for label, text in found:
        print(f"  {label + ':':<16} {text}")
    for h in hints:
        print(f"\n  Note: {h}")
    if (vault / "cockpit.json").exists():
        new = init.missing(vault, proposal)
        print("\ncockpit.json already exists and stays as it is.")
        if new:
            print("It does not mention these settings, which fit your vault:\n\n" + init.dump(new))
        return
    print("\nProposed cockpit.json:\n\n" + init.dump(proposal) + "\n")
    if not yes:
        try:
            yes = input(f"Write it to {vault / 'cockpit.json'}? Your pages stay as they are. [y/N] ").strip().lower() in ("y", "yes", "j", "ja")
        except EOFError:
            print()
    if not yes:
        print("Nothing written.")
        return
    init.write(vault, proposal)
    call = f"vault-cockpit --vault {shlex.quote(str(vault))}"
    print("Written. Next:\n")
    if any("`migrate`" in h for h in hints):
        print(f"  {call} migrate        see how your list would be split, then add --write")
    print(f"  {call} serve")


def _demo(port, to):
    from .server import serve
    if to:
        print(f"Sample vault: {init.copy_demo(to)}")
        return
    for name in ("SIGTERM", "SIGHUP"):  # closing the terminal also has to remove the copy
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    with tempfile.TemporaryDirectory(prefix="vault-cockpit-") as d:
        print("This is a fictional vault. Try anything, your changes are gone when you stop.")
        serve(config.load(init.copy_demo(Path(d) / "demo-vault")), port, find_port=True)


def _print(obj, as_json):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    elif isinstance(obj, list):
        for row in obj:
            print(row)
    else:
        print(obj)


def _first_id(cfg, text):
    import re
    m = re.search(re.escape(cfg["id_prefix"]) + r"\d+", text)
    return m.group(0) if m else None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vault-cockpit", description="Keep open questions and decisions in an LLM wiki.")
    ap.add_argument("--vault", help="vault root (default: $VAULT_COCKPIT_VAULT or .)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="start the local web cockpit")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--app", action="store_true", help=argparse.SUPPRESS)  # started by the Mac app

    n = sub.add_parser("init", help="read the vault and propose a cockpit.json")
    n.add_argument("--yes", action="store_true", help="write the file without asking")

    dm = sub.add_parser("demo", help="open the cockpit with a fictional sample vault")
    dm.add_argument("--port", type=int, default=8765)
    dm.add_argument("--to", metavar="DIR", help="copy the sample vault to a new folder instead of opening it")

    sub.add_parser("mcp", help="serve the agent's tools over MCP on stdin/stdout")

    m = sub.add_parser("migrate", help="split the overview page into one file per item (dry run by default)")
    m.add_argument("--write", action="store_true", help="actually write the files")
    m.add_argument("--json", action="store_true")

    sub.add_parser("generate", help="regenerate the overview page from the item files")

    i = sub.add_parser("inbox", help="answers and decision drafts queued for Claude")
    i.add_argument("--json", action="store_true")

    st = sub.add_parser("stale", help="wiki pages that newer sources refer to")
    st.add_argument("--json", action="store_true")

    d = sub.add_parser("done", help="Claude reports an inbox entry as integrated")
    d.add_argument("target", help="item id, decision slug or page name")

    sg = sub.add_parser("suggest", help="Claude proposes a triage verdict for an item")
    sg.add_argument("id")
    sg.add_argument("verdict", choices=["done", "stale", "duplicate", "keep"])
    sg.add_argument("reason")

    n = sub.add_parser("add", help="add an open item")
    n.add_argument("title")
    n.add_argument("--text", default="")
    n.add_argument("--domain", default="")
    n.add_argument("--page", action="append", default=[], help="wiki page slug, repeatable")
    n.add_argument("--decision", default="", help="decision slug this is a review hint for")
    n.add_argument("--origin", default="", help="where the item came from, e.g. an ingest")

    ls = sub.add_parser("list", help="list open items")
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--all", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "init":
            return _init(args.vault or os.environ.get("VAULT_COCKPIT_VAULT") or ".", args.yes)
        if args.cmd == "demo":
            return _demo(args.port, args.to)
    except (OSError, RuntimeError) as e:
        sys.exit(f"error: {e}")
    cfg = _vault(args)
    try:
        if args.cmd == "serve":
            from .server import serve, serve_app
            serve_app(cfg, args.port) if args.app else serve(cfg, args.port, not args.no_browser)
        elif args.cmd == "mcp":
            from . import mcp
            mcp.serve(cfg)
        elif args.cmd == "migrate":
            summary, drafts = migrate.run(cfg, write=args.write)
            if args.json:
                _print({"summary": summary, "items": drafts}, True)
            else:
                _print(json.dumps(summary, ensure_ascii=False, indent=2), False)
                if not drafts:
                    what = "no open questions found in" if cfg.path("overview").exists() else "no overview page at"
                    print(f"{what} {cfg['paths']['overview']}, nothing to migrate.")
                elif not args.write:
                    print("dry run, nothing written. Add --write to migrate.")
        elif args.cmd == "generate":
            with Transaction(cfg, "cockpit: regenerate overview") as tx:
                tx.write(cfg.path("overview"), generate.overview(cfg))
            print(cfg["paths"]["overview"])
        elif args.cmd == "inbox":
            rows = knowledge.inbox(cfg)
            _print(rows if args.json else [f"{r['kind']:8} {r['id']}  {r['title']}\n         {r['path']}" for r in rows],
                   args.json)
        elif args.cmd == "stale":
            rows = knowledge.stale(cfg)
            _print(rows if args.json else [f"{len(r['new_sources']):3} new since {max(r['updated'], r['verified'])}  {r['slug']}"
                                           for r in rows], args.json)
        elif args.cmd == "done":
            _print(actions.integrated(cfg, args.target)["files"], False)
        elif args.cmd == "suggest":
            other = (_first_id(cfg, args.reason) or "") if args.verdict == "duplicate" else ""
            print(actions.suggest(cfg, args.id, args.verdict, args.reason, other)["id"])
        elif args.cmd == "add":
            r = actions.create_item(cfg, args.title, args.text, args.domain, args.page, "", args.decision, args.origin)
            print(r["id"])
        elif args.cmd == "list":
            rows = [i for i in store.items(cfg) if args.all or i["status"] in ("open", "waiting")]
            if args.json:
                _print(rows, True)
            else:
                _print([f"{i['id']}  {i['status_raw']:<11} {i['domain']:<10} {i['title']}" for i in rows], False)
    except CheckFailed as e:
        print("checks failed, nothing was written:", file=sys.stderr)
        for p in e.problems:
            print("  -", p, file=sys.stderr)
        sys.exit(2)
    except (actions.Invalid, KeyError, OSError, RuntimeError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
