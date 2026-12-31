"""MCP server on stdin/stdout: the agent's side of the cockpit as checked tools.

It offers what an agent may do: read, record questions, propose, report back.
Answering, closing and deciding stay with the human in the web cockpit, so
there are deliberately no tools for them.

Speaks the stateless protocol (2026-07-28) and the older ones that open with
an `initialize` handshake. Standard library only.
"""
import json
import os
import sys

from . import __version__, actions, cleanup, knowledge, store, structure
from .txn import CheckFailed

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
INFO = {"name": "vault-cockpit", "version": __version__}
INSTRUCTIONS = (
    "Open questions and decisions of a Markdown wiki. Start with get_inbox: these are answers the human gave. "
    "Work each one into the wiki pages, citing the evidence file, then call mark_integrated. "
    "Record new questions with add_open_item instead of editing the overview page, and search first so that "
    "nothing is asked twice. Only the human answers, closes and decides, in the web cockpit. "
    "The vault's own schema file takes precedence."
)


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


# -- tools --------------------------------------------------------------------

def _brief(i):
    keys = ("id", "title", "status", "domain", "owner", "created", "due", "pages", "decision", "suggestion")
    return {k: i[k] for k in keys if i[k]}


def list_open_items(cfg, query="", domain="", include_closed=False, limit=50):
    words = query.lower().split()
    rows = []
    for i in store.items(cfg):
        if not include_closed and i["status"] not in ("open", "waiting"):
            continue
        if domain and i["domain"] != domain:
            continue
        hay = " ".join([i["id"], i["title"], i["text"], i["origin"], *i["pages"]]).lower()
        if all(w in hay for w in words):
            rows.append(_brief(i))
    return {"total": len(rows), "items": rows[:limit]}


def get_open_item(cfg, id):
    return store.parse_item(cfg, store.item_path(cfg, id))


def list_decisions(cfg, query="", include_ended=False):
    words = query.lower().split()
    keys = ("slug", "title", "status", "domain", "subject", "decided_on", "summary", "superseded_by", "hints")
    rows = []
    for d in store.decisions(cfg):
        if not include_ended and d["status"] in ("superseded", "withdrawn"):
            continue
        if all(w in " ".join([d["slug"], d["title"], d["subject"], d["summary"]]).lower() for w in words):
            rows.append({k: d[k] for k in keys if d[k]})
    return {"total": len(rows), "decisions": rows}


def get_decision(cfg, slug):
    return store.parse_decision(cfg, store.decision_path(cfg, slug))


def get_inbox(cfg):
    rows = knowledge.inbox(cfg)
    return {"total": len(rows), "entries": rows}


def list_stale_pages(cfg, limit=20):
    rows = knowledge.stale(cfg)
    return {"total": len(rows), "pages": rows[:limit]}


def add_open_item(cfg, title, text="", domain="", pages=(), decision="", origin=""):
    return actions.create_item(cfg, title, text, domain, list(pages), "", decision, origin)


def suggest_triage(cfg, id, verdict, reason, duplicate_of=""):
    return actions.suggest(cfg, id, verdict, reason, duplicate_of)


def get_structure(cfg):
    o = structure.overview(cfg)
    line = lambda rows: ", ".join(f"{r['word']} ({r['n']})" for r in rows)
    slugs = lambda f: {"total": f["total"], "pages": [p["slug"] for p in f["pages"]]}
    return {
        "types": {t["type"] or "(none)": t["n"] for t in o["types"]},
        "relations": [{"field": r["field"], "usually_means": r["main"], "wrong_kind": r["other"], "missing_page": r["broken"]} for r in o["relations"]],
        "words": {w["field"]: line(w["values"]) for w in o["words"]},
        "similar_words": {w["field"]: [line(g) for g in w["variants"]] for w in o["words"] if w["variants"]},
        "similar_tags": [line(g) for g in o["tags"]["variants"]],
        "tags_used_more_than_once": line(o["tags"]["often"]),
        "missing_fields": [{"type": m["type"], "field": m["field"], "pages": [p["slug"] for p in m["pages"]]} for m in o["missing"]],
        "sources_without_connection": slugs(o["loose"]), "pages_without_inbound_link": slugs(o["orphans"]),
        "already_suggested": [{k: s[k] for k in ("id", "kind", "field", "words", "to", "page")} for s in cleanup._load(cfg)["open"]],
    }


def suggest_cleanup(cfg, kind, field, reason, to="", words=(), page=""):
    return cleanup.suggest(cfg, kind, field, reason, to, words, page)


def mark_integrated(cfg, id):
    kind = {e["id"]: e["kind"] for e in get_inbox(cfg)["entries"]}.get(id)
    if kind is None:
        raise actions.Invalid(f"{id} is not in the inbox")
    if kind == "thought":
        raise actions.Invalid("a thought leaves the inbox by itself once a wiki page links it")
    return actions.integrated(cfg, id)


def _s(description, **more):
    return dict(type="string", description=description, **more)


def _tool(fn, title, description, props=None, required=(), writes=False):
    schema = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return fn.__name__, fn, {
        "name": fn.__name__, "title": title, "description": description, "inputSchema": schema,
        "annotations": {"readOnlyHint": not writes, "destructiveHint": False, "openWorldHint": False},
    }


_ALL = [
    _tool(get_inbox, "Read the inbox",
          "What the human handed over in the cockpit. item and decision: work the answer into the wiki pages; `answer` "
          "holds the exact words. page: bring it up to date from the listed sources. thought: link the human's own "
          "note on the pages it concerns, without rewording it. If no page fits, leave it and say so. doubt: the human objects to a "
          "statement; check it against `sources`, then correct it, back it with a source or mark it as refuted on the page. Never delete it, "
          "and keep the marker at the end of the line. If marker_missing is set, put the marker back first."),
    _tool(list_stale_pages, "List pages behind their sources",
          "Wiki pages that newer sources refer to but that do not mention them yet, the most important first. Read the "
          "sources, then update the page and its date. Good for a maintenance run.",
          {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Default 20"}}),
    _tool(list_open_items, "List open items",
          "Open and waiting questions, newest first. Search here before adding a question.",
          {"query": _s("Words that all have to occur in the title, text, origin or pages"),
           "domain": _s("Only this domain"),
           "include_closed": {"type": "boolean", "description": "Also answered, discarded and duplicate items"},
           "limit": {"type": "integer", "minimum": 1, "maximum": 500, "description": "Default 50"}}),
    _tool(get_open_item, "Read an open item",
          "One item with its text, history, evidence files and latest answer.",
          {"id": _s("Item id, for example O-0042")}, ["id"]),
    _tool(list_decisions, "List decisions",
          "The decision register: what holds, and which review hints are open.",
          {"query": _s("Words that all have to occur in the title, subject or summary"),
           "include_ended": {"type": "boolean", "description": "Also superseded and withdrawn decisions"}}),
    _tool(get_decision, "Read a decision", "One decision with all its sections.",
          {"slug": _s("Decision slug, for example 2026-09-02-hosted-search")}, ["slug"]),
    _tool(add_open_item, "Add an open item",
          "Record a question that only the human can answer. Keep it to one question and give the context needed to "
          "answer it. Do not add what the vault already answers.",
          {"title": _s("The question in one sentence"), "text": _s("Context in Markdown"), "domain": _s("Domain"),
           "pages": {"type": "array", "items": {"type": "string"},
                     "description": "Slugs of the wiki pages it concerns. They have to exist."},
           "decision": _s("Slug of a decision, if this is a hint to review it"),
           "origin": _s("Where the question came from, for example an ingest")}, ["title"], writes=True),
    _tool(suggest_triage, "Propose closing an item",
          "Propose that an open item is done, stale or a duplicate. The human confirms or rejects it in the cockpit. "
          "`keep` takes an earlier proposal back.",
          {"id": _s("Item id"), "verdict": {"type": "string", "enum": ["done", "stale", "duplicate", "keep"]},
           "reason": _s("A reason the human can check at a glance, with the source"),
           "duplicate_of": _s("The other item's id. Required for duplicate.")}, ["id", "verdict", "reason"], writes=True),
    _tool(get_structure, "Look at the structure",
          "The kinds of pages, relations, words and tags the vault really uses, and what does not fit. Use it to find "
          "things to tidy up. similar_words and similar_tags only compare the spelling: judge the meaning yourself, "
          "and look for words with the same meaning that are spelled differently."),
    _tool(suggest_cleanup, "Suggest a change to page fields",
          "Suggest one change for the human to confirm in the cockpit, which then writes it. Do not edit the pages "
          "yourself. merge: the words of a field become `to` on all pages, only if they mean the same in this vault. "
          "set: give a page a missing field, for example a summary read from the page. move: a page names something in "
          "the wrong field; `to` is the right field, or empty to remove it. Leave out what is doubtful.",
          {"kind": {"type": "string", "enum": list(cleanup.KINDS)}, "field": _s("The field, for example tags"),
           "words": {"type": "array", "items": {"type": "string"}, "description": "merge: the words to replace. move: the names to move."},
           "to": _s("merge: the word that stays, usually the more frequent one. set: the value. move: the other field"),
           "page": _s("The page, for set and move"),
           "reason": _s("One short sentence in the language of the vault that helps the human decide")},
          ["kind", "field", "reason"], writes=True),
    _tool(mark_integrated, "Report an inbox entry as worked in",
          "Take an item, decision, page or doubt out of the inbox after the wiki is up to date. It does not close or decide anything: "
          "a doubt goes back to the human, who settles it.",
          {"id": _s("Id of an item, decision, page or doubt from get_inbox")}, ["id"], writes=True),
]
TOOLS = {name: (fn, spec) for name, fn, spec in _ALL}

_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


def _check_args(schema, args):
    if not isinstance(args, dict):
        raise actions.Invalid("arguments must be an object")
    for k in schema.get("required", ()):
        if k not in args:
            raise actions.Invalid(f"{k} is required")
    for k, v in args.items():
        p = schema["properties"].get(k)
        if p is None:
            raise actions.Invalid(f"unknown argument {k}")
        if not isinstance(v, _TYPES[p["type"]]) or (p["type"] == "integer" and isinstance(v, bool)):
            raise actions.Invalid(f"{k} must be of type {p['type']}")
        if p["type"] == "array" and not all(isinstance(x, str) for x in v):
            raise actions.Invalid(f"{k} must contain strings")
        if "enum" in p and v not in p["enum"]:
            raise actions.Invalid(f"{k} must be one of {', '.join(p['enum'])}")
        if p["type"] == "integer" and not p["minimum"] <= v <= p["maximum"]:
            raise actions.Invalid(f"{k} must be between {p['minimum']} and {p['maximum']}")


def call_tool(cfg, name, args):
    if name not in TOOLS:
        raise RpcError(-32602, f"Unknown tool: {name}")
    fn, spec = TOOLS[name]
    failed = False
    try:
        _check_args(spec["inputSchema"], args)
        out = json.dumps(fn(cfg, **args), ensure_ascii=False, indent=1)
    except CheckFailed as e:
        failed, out = True, "Checks failed, nothing was written:\n" + "\n".join(f"- {p}" for p in e.problems)
    except KeyError as e:
        failed, out = True, f"Not found: {e.args[0] if e.args else e}"
    except (actions.Invalid, ValueError, RuntimeError, OSError) as e:
        failed, out = True, f"{e}"
    return {"content": [{"type": "text", "text": out}], "isError": failed}


# -- protocol -----------------------------------------------------------------

class Server:
    def __init__(self, cfg):
        self.cfg = cfg
        self.legacy = False  # set by an `initialize` handshake

    def handle(self, msg):
        """Answer one decoded message; None if there is nothing to send."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return self._error(None, RpcError(-32600, "Invalid request"))
        if "method" not in msg or "id" not in msg:
            return None  # a notification or a stray response
        try:
            return {"jsonrpc": "2.0", "id": msg["id"], "result": self._dispatch(msg["method"], msg.get("params") or {})}
        except RpcError as e:
            return self._error(msg["id"], e)
        except Exception as e:  # keep the session alive
            print(f"vault-cockpit mcp: {type(e).__name__}: {e}", file=sys.stderr)
            return self._error(msg["id"], RpcError(-32603, "Internal error"))

    @staticmethod
    def _error(id_, e):
        err = {"code": e.code, "message": e.message}
        if e.data is not None:
            err["data"] = e.data
        return {"jsonrpc": "2.0", "id": id_, "error": err}

    def _dispatch(self, method, params):
        if not isinstance(params, dict):
            raise RpcError(-32602, "params must be an object")
        meta = params.get("_meta")
        meta = meta if isinstance(meta, dict) else {}
        version = meta.get(META + "protocolVersion")
        if version is None and method == "initialize":
            self.legacy = True
            asked = params.get("protocolVersion")
            return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}},
                    "serverInfo": INFO, "instructions": INSTRUCTIONS}
        if version is None and self.legacy:
            return {} if method == "ping" else self._common(method, params)
        if version is None:
            raise RpcError(-32602, f"Missing _meta field {META}protocolVersion")
        if version != MODERN:
            raise RpcError(-32022, "Unsupported protocol version", {"supported": [MODERN], "requested": version})
        if not isinstance(meta.get(META + "clientCapabilities"), dict):
            raise RpcError(-32602, f"Missing _meta field {META}clientCapabilities")
        if method == "server/discover":
            result = {"supportedVersions": [MODERN], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS}
        else:
            result = self._common(method, params)
        if method != "tools/call":
            result.update(ttlMs=3600000, cacheScope="public")
        return dict(result, resultType="complete", _meta={META + "serverInfo": INFO})

    def _common(self, method, params):
        if method == "tools/list":
            return {"tools": [spec for _, spec in TOOLS.values()]}
        if method == "tools/call":
            args = params.get("arguments")
            return call_tool(self.cfg, params.get("name"), {} if args is None else args)
        raise RpcError(-32601, f"Method not found: {method}")


def run(cfg, inp, out):
    """Serve newline-delimited JSON-RPC until the input ends."""
    server = Server(cfg)
    for line in iter(inp.readline, b""):
        if not line.strip():
            continue
        try:
            reply = server.handle(json.loads(line))
        except ValueError:
            reply = server._error(None, RpcError(-32700, "Parse error"))
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            out.flush()


def serve(cfg):
    # The vault's own lint, index and git commands run as child processes. Give them
    # stderr and an empty input, so that nothing but protocol messages is on the pipe.
    inp, out = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    try:
        run(cfg, inp, out)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
