"""Minimal, format-preserving frontmatter handling.

Reads the YAML subset LLM wikis actually use (scalars, quoted strings, inline
lists, block lists) and edits single keys in place, so a write never reflows
the rest of a hand-written header. Pages without frontmatter may start with
`key:: value` lines instead, as Logseq writes them; those are kept in that form.
"""
import re

_FM = re.compile(r"^---\n(.*?)\n---[ \t]*\n?", re.S)
_KEY = re.compile(r"^([A-Za-z_][\w-]*(?=:)|[^\W_][^:\n]*?(?=:(?:[ \t]|$))):[ \t]*(.*)$")
_PROP = re.compile(r"^((?:- )?[ \t]*)([^\W\d_][\w./-]*)::(?:[ \t]+(.*)|[ \t]*)$")


def _props(text):
    """The leading `key:: value` lines and the rest of the text."""
    lines, n = text.split("\n"), 0
    while n < len(lines) and _PROP.match(lines[n]):
        n += 1
    return lines[:n], "\n".join(lines[n:])


def _prop_value(raw):
    raw = (raw or "").strip()
    parts = re.findall(r"\[\[([^\]]+)\]\]", raw)
    if parts and not re.sub(r"\[\[[^\]]+\]\]|[,\s]", "", raw):
        return parts if len(parts) > 1 else parts[0]
    return raw == "true" if raw in ("true", "false") else raw or None


def _set_props(text, fields):
    lines, body = _props(text)
    for key, v in fields.items():
        at = next((i for i, l in enumerate(lines) if _PROP.match(l).group(2) == key), None)
        lead = _PROP.match(lines[at if at is not None else -1]).group(1)
        if at is None and lead.startswith("- "):
            lead = "  " + lead[2:]
        val = ", ".join(map(str, v)) if isinstance(v, list) else dump_scalar(v) if isinstance(v, bool) or v is None else str(v)
        line = f"{lead}{key}:: {val}".rstrip()
        if at is None:
            lines.append(line)
        else:
            lines[at] = line
    return "\n".join(lines) + "\n" + body


def split(text):
    """Return (header_lines, body). header_lines is None without frontmatter."""
    m = _FM.match(text.lstrip("\ufeff"))
    if not m:
        return None, text
    return m.group(1).split("\n"), text.lstrip("\ufeff")[m.end():]


def _scalar(raw):
    raw = raw.strip()
    if raw == "" or raw in ("~", "null"):
        return None
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_scalar(x) for x in _split_inline(inner)]
    if raw in ("true", "false"):
        return raw == "true"
    return raw


def _split_inline(s):
    out, cur, q = [], "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out if x.strip()]


def _spans(lines):
    """Map key -> (start, end) line span, including block list items."""
    spans, i = {}, 0
    while i < len(lines):
        m = _KEY.match(lines[i])
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and (lines[j].startswith((" ", "\t", "- ")) or lines[j] == "-" or lines[j].strip() == ""):
            if lines[j].strip() == "" and (j + 1 >= len(lines) or _KEY.match(lines[j + 1])):
                break
            j += 1
        spans[m.group(1)] = (i, j)
        i = j
    return spans


def parse(text):
    """Return (data, body). data is {} without frontmatter."""
    lines, body = split(text)
    if lines is None:
        props, rest = _props(text)
        return ({_PROP.match(l).group(2): _prop_value(_PROP.match(l).group(3)) for l in props}, rest) if props else ({}, body)
    data = {}
    for key, (a, b) in _spans(lines).items():
        first = _KEY.match(lines[a]).group(2)
        rest = [l.strip() for l in lines[a + 1:b] if l.strip()]
        if first.strip() == "" and rest and all(l.startswith("- ") or l == "-" for l in rest):
            data[key] = [_scalar(l[1:]) for l in rest]
        elif first.strip() == "" and rest:
            data[key] = None  # nested mapping or block scalar: preserved, not interpreted
        else:
            data[key] = _scalar(first)
    return data, body


_PLAIN = re.compile(r"^[\w./@+-][\w ./@+()-]*$", re.U)


def dump_scalar(v, item=False):
    if v is None:
        return ""
    if v is True or v is False:
        return "true" if v else "false"
    s = str(v)
    if item and " " in s:
        # list items with blanks stay quoted: line-based wiki lints split them otherwise
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if _PLAIN.match(s) and s not in ("true", "false", "null", "~") and not s.endswith(" "):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _dump(key, v, block):
    if isinstance(v, list):
        if not v:
            return [f"{key}: []"]
        if block:
            return [f"{key}:"] + [f"  - {dump_scalar(x, True)}" for x in v]
        return [f"{key}: [" + ", ".join(dump_scalar(x, True) for x in v) + "]"]
    out = dump_scalar(v)
    return [f"{key}: {out}" if out != "" else f"{key}:"]


BLOCK_LISTS = {"sources"}


def set_fields(text, **fields):
    """Set keys in place. Keeps order and style; new keys go to the end."""
    lines, body = split(text)
    if lines is None and _props(text)[0]:
        return _set_props(text, fields)
    if lines is None:
        lines, body = [], text.lstrip("\ufeff")
    for key, v in fields.items():
        spans = _spans(lines)
        if key in spans:
            a, b = spans[key]
            # sources always as a block list: wiki lints read RAW paths line by line
            was_block = b - a > 1 or key in BLOCK_LISTS
            lines[a:b] = _dump(key, v, was_block)
        else:
            lines.extend(_dump(key, v, key in BLOCK_LISTS))
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def drop_fields(text, *keys):
    """Remove keys from the header, leaving every other line as it is."""
    lines, body = split(text)
    if lines is None:
        props, rest = _props(text)
        keep = [l for l in props if _PROP.match(l).group(2) not in keys]
        return "\n".join(keep + [rest]) if len(keep) < len(props) else text
    for key in keys:
        spans = _spans(lines)
        if key in spans:
            a, b = spans[key]
            del lines[a:b]
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def render(data, body, block_lists=BLOCK_LISTS):
    lines = []
    for k, v in data.items():
        lines.extend(_dump(k, v, k in block_lists))
    return "---\n" + "\n".join(lines) + "\n---\n" + body


LINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")


def links(text):
    return [m.strip() for m in LINK.findall(text)]
