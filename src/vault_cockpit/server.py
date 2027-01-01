"""Local web server. Binds to 127.0.0.1 only; every write needs the session token."""
import json
import secrets
import socket
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, unquote, urlsplit

from . import actions, cleanup, config, connect, init, knowledge, questions, search, store, structure, writing
from .txn import CheckFailed


def _web(name):
    return resources.files("vault_cockpit").joinpath("web/" + name).read_text(encoding="utf-8")


def state(cfg):
    items = store.items(cfg)
    for i in items:
        i["due_now"] = bool(store.is_due(cfg, i))
    pages = knowledge.scan(cfg)
    stale, unread = knowledge.stale(cfg, pages), knowledge.unread(cfg, pages)
    thought_today = any(p.stem.startswith(store.today()) for p in knowledge.thoughts(cfg))
    return {"config": cfg.public(), "today": store.today(), "claude": writing.available(cfg), "claude_on": bool(cfg["claude"]), "items": items, "decisions": store.decisions(cfg),
            "cleanup": cleanup.count(cfg), "care": knowledge.due_today(cfg, pages, stale), "stale_total": len(stale),
            "setup": {"path": str(cfg.vault), "configured": (cfg.vault / "cockpit.json").exists(), "pages": len(pages), "sources": sum(p["is_source"] for p in pages.values()),
                      "source_type": knowledge.source_types(cfg)},
            "reading": unread, "think": unread[0]["slug"] if unread and not thought_today else "",
            "doubts": knowledge.doubts(cfg, pages),
            "inbox": [{k: e[k] for k in ("kind", "id", "title", "path")} for e in knowledge.inbox(cfg, pages)]}


def setup(cfg):
    """What the cockpit found in a vault without settings, for the owner to confirm."""
    proposal, found, hints = init.propose(cfg.vault)
    keys = {v: k for k, v in init.LABELS.items()}
    paths = proposal["paths"]
    return {"path": str(cfg.vault), "readonly": cfg.readonly, "config": init.dump(proposal),
            "found": [{"label": keys[label], "key": n.key, "args": n.args} for label, n in found],
            "hints": [{"key": n.key, "args": n.args} for n in hints],
            "writes": ["cockpit.json"] + [paths[k] for k in ("items", "overview", "log")] + paths["decisions"]
            + [paths[k] for k in ("raw_answers", "raw_decisions", "raw_thoughts")]}


def confirm(cfg):
    """Write the proposed cockpit.json and go on with it."""
    if not cfg.readonly:
        raise actions.Invalid("this vault already has its settings")
    try:
        init.write(cfg.vault, init.propose(cfg.vault)[0])
    except FileExistsError:
        pass  # somebody wrote one meanwhile: that one counts
    cfg.data = config.load(cfg.vault).data
    cfg.readonly = False
    return {"files": ["cockpit.json"]}


ITEM_ACTIONS = {
    "answer": lambda cfg, i, b: actions.answer(cfg, i, b.get("text", ""), b.get("then", "integrate"), b.get("decision"), b.get("due", ""),
                                                 b.get("dictated", ""), b.get("said_by", "")),
    "snooze": lambda cfg, i, b: actions.snooze(cfg, i, b.get("due", ""), b.get("asked")),
    "reopen": lambda cfg, i, b: actions.reopen(cfg, i),
    "discard": lambda cfg, i, b: actions.discard(cfg, i, b.get("text", ""), b.get("dictated", "")),
    "duplicate": lambda cfg, i, b: actions.duplicate(cfg, i, b.get("other", "")),
    "owner": lambda cfg, i, b: actions.set_owner(cfg, i, b.get("owner", "")),
}


def make_handler(cfg, token, port):
    runner = questions.Runner(cfg)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "vault-cockpit"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else (
                json.dumps(body, ensure_ascii=False).encode() if ctype == "application/json" else body.encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            path = self.path.split("?")[0]
            if path == "/":
                return self._send(200, _web("index.html").replace("__COCKPIT_TOKEN__", token), "text/html")
            if path == "/icon.svg":
                return self._send(200, _web("icon.svg"), "image/svg+xml")
            if path == "/api/state":
                return self._send(200, state(cfg))
            try:
                if path == "/api/setup":
                    return self._send(200, setup(cfg))
                if path == "/api/claude":
                    return self._send(200, connect.status(cfg))
                if path == "/api/sent":
                    return self._send(200, {"rows": writing.sent(cfg)})
                if path == "/api/cleanup":
                    return self._send(200, cleanup.overview(cfg))
                if path == "/api/structure":
                    return self._send(200, structure.overview(cfg))
                if path == "/api/knowledge":
                    return self._send(200, knowledge.overview(cfg))
                if path in ("/api/changes", "/api/diff"):
                    q = parse_qs(urlsplit(self.path).query)
                    days = min(3650, max(1, int(q.get("days", ["30"])[0])))
                    return self._send(200, knowledge.changes(cfg, days) if path == "/api/changes"
                                      else knowledge.diff(cfg, q.get("page", [""])[0], days))
                if path == "/api/check":
                    return self._send(200, {"questions": questions.questions(cfg), "runs": questions.runs(cfg),
                                            "run": runner.state()})
            except (KeyError, ValueError) as e:
                return self._send(404, {"error": f"not found: {e}"})
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            if not secrets.compare_digest(self.headers.get("X-Cockpit-Token", ""), token):
                return self._send(403, {"error": "bad token"})
            origin = self.headers.get("Origin")
            if origin and origin.split("//")[-1] not in allowed_hosts:
                return self._send(403, {"error": "bad origin"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                parts = [unquote(p) for p in self.path.split("?")[0].split("/") if p][1:]  # drop "api"
                result = self._route(parts, body)
                return self._send(200, result)
            except actions.Invalid as e:
                return self._send(400, {"error": str(e)})
            except KeyError as e:
                return self._send(404, {"error": f"not found: {e}"})
            except CheckFailed as e:
                return self._send(409, {"error": "checks failed, nothing was written", "problems": e.problems,
                                        "output": e.output[-4000:]})
            except Exception as e:  # pragma: no cover
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _route(self, parts, b):
            if parts == ["setup"]:
                return confirm(cfg)
            if parts == ["items"]:
                return actions.create_item(cfg, b.get("title", ""), b.get("text", ""), b.get("domain", ""),
                                           b.get("pages", []), b.get("owner", ""), b.get("decision", ""))
            if len(parts) == 3 and parts[0] == "items" and parts[2] in ITEM_ACTIONS:
                return ITEM_ACTIONS[parts[2]](cfg, parts[1], b)
            if len(parts) == 2 and parts[0] == "integrated":
                return actions.integrated(cfg, parts[1])
            if parts == ["park"]:
                return actions.park(cfg, b.get("ids", []), b.get("due", ""))
            if parts == ["unpark"]:
                return actions.unpark(cfg)
            if parts == ["search"]:
                return search.search(cfg, str(b.get("q", ""))[:2000], str(b.get("all", "")))
            if parts == ["text"]:
                return search.file_text(cfg, str(b.get("path", "")), str(b.get("page", "")))
            if parts == ["thoughts"]:
                return actions.add_thought(cfg, b.get("text", ""), b.get("dictated", ""))
            if len(parts) == 2 and parts[0] == "source":
                return search.source_text(cfg, parts[1], b.get("statements", []))
            if parts == ["triage"]:
                return actions.triage(cfg, b.get("verdicts", []))
            if parts == ["decisions"]:
                return actions.create_decision(cfg, b.get("title", ""), b.get("subject", ""), b.get("text", ""),
                                               b.get("domain", ""), b.get("decided_by", ""), dictated=b.get("dictated", ""))
            if len(parts) == 3 and parts[0] == "decisions":
                return actions.review_decision(cfg, parts[1], parts[2], b.get("text", ""), b.get("title", ""),
                                               bool(b.get("confirm_triggers")), b.get("dictated", ""))
            if len(parts) == 3 and parts[0] == "pages":
                return actions.care(cfg, parts[1], parts[2])
            if len(parts) == 2 and parts[0] == "read":
                return actions.read_source(cfg, parts[1], b.get("text", ""), b.get("dictated", ""), b.get("doubts", []), b.get("rest", True) is not False)
            if len(parts) == 3 and parts[0] == "doubts":
                return actions.review_doubt(cfg, parts[1], parts[2], b.get("text", ""), b.get("dictated", ""))
            if len(parts) == 2 and parts[0] == "write":
                word = writing.claude if b.get("engine") == "claude" else writing.prompt
                return word(cfg, parts[1], b.get("text", ""), b.get("lang", "en"), question=b.get("question", ""), context=b.get("context", ""))
            if parts == ["claude", "connect"]:
                return connect.connect(cfg)
            if parts == ["claude", "switch"]:
                return writing.switch(cfg, b.get("on"))
            if parts == ["claude", "open"]:
                return connect.open_claude(cfg, b.get("lang", "en"), b.get("task", "inbox"))
            if parts == ["cleanup", "apply"]:
                return cleanup.apply(cfg, b.get("changes", []))
            if parts == ["cleanup", "undo"]:
                return cleanup.undo(cfg)
            if len(parts) == 3 and parts[0] == "cleanup" and parts[2] == "decline":
                return cleanup.decline(cfg, parts[1])
            if parts == ["check", "setup"]:
                return questions.setup(cfg)
            if parts == ["check", "start"]:
                return runner.start()
            if parts == ["check", "cancel"]:
                return runner.cancel()
            raise KeyError("/".join(parts))

    return Handler


def _listening(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def serve_app(cfg, port=0):
    """For a program that shows the cockpit in a window of its own: reports the address as one line of
    JSON and ends as soon as that program closes its end of standard input, also when it crashes."""
    port = 0 if port and _listening(port) else port
    httpd = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    port = httpd.server_address[1]
    httpd.RequestHandlerClass = make_handler(cfg, secrets.token_urlsafe(24), port)
    httpd.daemon_threads = True

    def wait():
        while sys.stdin.buffer.read(1024):
            pass
        httpd.shutdown()
    threading.Thread(target=wait, daemon=True).start()
    print(json.dumps({"url": f"http://127.0.0.1:{port}/", "port": port}), flush=True)
    httpd.serve_forever()
    httpd.server_close()


def serve(cfg, port=8765, open_browser=True, find_port=False):
    if _listening(port):  # asked first: Windows would let two servers share a port
        if not find_port:
            raise RuntimeError(f"port {port} is in use, maybe by another cockpit; choose one with --port")
        port = next((p for p in range(port + 1, port + 20) if not _listening(p)), port)
    token = secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(cfg, token, port))
    url = f"http://127.0.0.1:{port}/"
    print(f"Vault Cockpit for {cfg.vault} on {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
