"""Parse coding-agent session logs (Codex CLI, Claude Code) into a per-call context timeline."""
from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

CATS = ["system", "user", "tool_output", "tool_input", "assistant"]
CAT_LABELS = {
    "system": "System prompt + tools",
    "user": "Your messages",
    "tool_output": "Tool results",
    "tool_input": "Tool calls + patches",
    "assistant": "Agent replies + reasoning",
}

READ_PATTERNS = [
    re.compile(r"\bsed\s+-n\s+'[^']*'\s+(\S+)"),
    re.compile(r"\bsed\s+-n\s+\"[^\"]*\"\s+(\S+)"),
    re.compile(r"\b(?:cat|nl\s+-ba|head(?:\s+-n\s*\d+)?|tail(?:\s+-n\s*\d+)?|less|bat)\s+([^\s|;&>]+)"),
]


def est_tokens(text: str) -> int:
    return max(1, round(len(text) / 4)) if text else 0


@dataclass
class Item:
    kind: str  # one of CATS
    tokens: int
    label: str
    call_index: int  # model call this item belongs to
    phase: str = "in"  # "in": input to that call, "out": produced by that call (input to the next)


@dataclass
class Call:
    index: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    breakdown: dict = field(default_factory=dict)
    compacted: bool = False


@dataclass
class Session:
    agent: str
    title: str
    project: str
    model: str
    started: str
    window: int | None
    calls: list
    items: list
    reads: dict
    compactions: list


RANGE = re.compile(r"sed\s+-n\s+['\"]?(\d+),(\d+)p")


def _read_target(cmd: str) -> list[tuple]:
    """Files a shell command reads, each with the line range it reads ((1, huge) when unknown)."""
    m = RANGE.search(cmd)
    rng = (int(m.group(1)), int(m.group(2))) if m else (1, 10**9)
    out = []
    for pat in READ_PATTERNS:
        for m in pat.finditer(cmd):
            p = m.group(1).strip("'\"")
            if p.startswith("-") or p in (".", "..") or "*" in p:
                continue
            if p not in [o[0] for o in out]:
                out.append((p, rng))
    return out


def _short(s: str, n: int = 70) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _patch_label(patch: str) -> str:
    files = re.findall(r"\*\*\* (?:Update|Add|Delete) File: (\S+)", patch)
    if not files:
        return "patch"
    names = [os.path.basename(f) for f in files]
    return "patch: " + ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")


# ---------------------------------------------------------------- Codex CLI
def parse_codex(path: str) -> Session:
    meta, title, model, window = {}, "", "", None
    pending: list[Item] = []
    items: list[Item] = []
    calls: list[Call] = []
    call_cmd: dict[str, str] = {}
    reads: dict[str, list] = defaultdict(list)
    static_known = 0
    compactions = []

    for line in open(path, encoding="utf-8"):
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        typ, p = o.get("type"), o.get("payload") or {}
        ptype = p.get("type") if isinstance(p, dict) else None
        n = len(calls)
        if typ == "session_meta":
            meta = p
            static_known += est_tokens((p.get("base_instructions") or {}).get("text", ""))
        elif typ == "turn_context":
            model = p.get("model", model)
        elif ptype == "thread_name_updated":
            title = p.get("thread_name", "")
        elif ptype == "task_started":
            window = p.get("model_context_window") or window
        elif typ == "compacted" or ptype in ("context_compacted", "compacted"):
            compactions.append(n)
        elif typ == "response_item":
            if ptype == "message":
                text = "".join(c.get("text", "") for c in p.get("content", []) if isinstance(c, dict))
                role = p.get("role")
                if role == "developer":
                    static_known += est_tokens(text)
                    continue
                kind = "user" if role == "user" else "assistant"
                pending.append(Item(kind, est_tokens(text), _short(text, 60) if kind == "user" else "agent message", n))
            elif ptype == "reasoning":
                enc = p.get("encrypted_content") or ""
                summ = " ".join(s.get("text", "") for s in p.get("summary", []) if isinstance(s, dict))
                pending.append(Item("assistant", round(len(enc) * 0.75 / 4) + est_tokens(summ), "reasoning", n))
            elif ptype in ("function_call", "custom_tool_call"):
                raw = p.get("arguments") or p.get("input") or ""
                label = p.get("name", "tool")
                if ptype == "function_call":
                    try:
                        args = json.loads(raw)
                    except json.JSONDecodeError:
                        args = {}
                    cmd = args.get("cmd") or args.get("command") or ""
                    if isinstance(cmd, list):
                        cmd = " ".join(cmd)
                    if cmd:
                        call_cmd[p.get("call_id")] = cmd
                        label = cmd
                else:
                    if "*** Begin Patch" in raw:
                        label = _patch_label(raw)
                    call_cmd[p.get("call_id")] = label
                pending.append(Item("tool_input", est_tokens(raw), _short(label), n))
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                out = p.get("output") or ""
                if not isinstance(out, str):
                    out = json.dumps(out)
                cmd = call_cmd.get(p.get("call_id"), "tool output")
                tok = est_tokens(out)
                pending.append(Item("tool_output", tok, _short(cmd), n))
                for target, rng in _read_target(cmd):
                    reads[target].append((tok, rng))
        elif ptype == "token_count" and p.get("info"):
            info = p["info"]
            last = info.get("last_token_usage") or {}
            window = info.get("model_context_window") or window
            # items generated during this call (its outputs) enter context for the NEXT call
            # but anything logged before this token_count and after the previous was input or output of this call;
            # Codex logs the call's output items before its token_count, so they belong to the next call's input.
            calls.append(Call(n, last.get("input_tokens", 0), last.get("cached_input_tokens", 0), last.get("output_tokens", 0)))
            for it in pending:
                it.call_index = n
                it.phase = "out" if it.kind in ("assistant", "tool_input") else "in"
            # calibrate this call's output items to the reported output token count
            outs = [it for it in pending if it.phase == "out"]
            est = sum(it.tokens for it in outs)
            if est and last.get("output_tokens"):
                f = last["output_tokens"] / est
                for it in outs:
                    it.tokens = max(1, round(it.tokens * f))
            items.extend(pending)
            pending = []

    return _finish("Codex", title, meta.get("cwd", ""), model, meta.get("timestamp", ""), window, calls, items, reads,
                   compactions, static_known)


# ---------------------------------------------------------------- Claude Code
def parse_claude(path: str) -> Session:
    items: list[Item] = []
    calls: list[Call] = []
    seen_msg = set()
    tool_names: dict[str, str] = {}
    reads: dict[str, list] = defaultdict(list)
    compactions = []
    cwd, model, started, title = "", "", "", ""
    pending: list[Item] = []

    for line in open(path, encoding="utf-8"):
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        typ = o.get("type")
        cwd = cwd or o.get("cwd", "")
        started = started or o.get("timestamp", "")
        if typ == "summary":
            title = o.get("summary", title)
            continue
        if (typ == "system" and o.get("subtype") == "compact_boundary") or o.get("isCompactSummary"):
            compactions.append(len(calls))
            continue
        msg = o.get("message") or {}
        content = msg.get("content")
        if typ == "user":
            if isinstance(content, str):
                pending.append(Item("user", est_tokens(content), _short(content, 60), len(calls)))
                title = title or _short(content, 80)
            elif isinstance(content, list):
                for c in content:
                    if c.get("type") == "tool_result":
                        rc = c.get("content")
                        text = rc if isinstance(rc, str) else "".join(x.get("text", "") for x in (rc or []) if isinstance(x, dict))
                        label = tool_names.get(c.get("tool_use_id"), "tool result")
                        tok = est_tokens(text)
                        pending.append(Item("tool_output", tok, _short(label), len(calls)))
                        for target, rng in _read_target(label):
                            reads[target].append((tok, rng))
                    elif c.get("type") == "text":
                        pending.append(Item("user", est_tokens(c.get("text", "")), _short(c.get("text", ""), 60), len(calls)))
        elif typ == "assistant":
            mid = msg.get("id")
            usage = msg.get("usage") or {}
            model = msg.get("model", model)
            if mid and mid not in seen_msg and usage:
                seen_msg.add(mid)
                ctx = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                n = len(calls)
                calls.append(Call(n, ctx, usage.get("cache_read_input_tokens", 0), usage.get("output_tokens", 0)))
                for it in pending:
                    it.call_index = n
                items.extend(pending)
                pending = []
            for c in content or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text":
                    pending.append(Item("assistant", est_tokens(c.get("text", "")), "agent message", len(calls)))
                elif c.get("type") == "thinking":
                    pending.append(Item("assistant", est_tokens(c.get("thinking", "")), "reasoning", len(calls)))
                elif c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    name = c.get("name", "tool")
                    detail = inp.get("command") or inp.get("file_path") or inp.get("pattern") or inp.get("path") or ""
                    label = f"{name}: {detail}" if detail else name
                    if name == "Read" and inp.get("file_path"):
                        label = f"cat {inp['file_path']}"
                    tool_names[c.get("id")] = label
                    pending.append(Item("tool_input", est_tokens(json.dumps(inp)), _short(label), len(calls)))
    return _finish("Claude Code", title, cwd, model, started, 200_000, calls, items, reads, compactions, 0)


# ---------------------------------------------------------------- shared
def _finish(agent, title, cwd, model, started, window, calls, items, reads, compactions, static_known):
    if not calls:
        raise SystemExit("No model calls with token usage found in this log.")
    # static part = first call's input minus the dynamic items that were already present
    first_dyn = sum(it.tokens for it in items if it.call_index == 0 and it.phase == "in")
    static = max(static_known, calls[0].input_tokens - first_dyn)
    static = min(static, calls[0].input_tokens)
    running = Counter()
    by_call = defaultdict(list)
    for it in items:
        by_call[it.call_index].append(it)
    reset_at = set(compactions)
    for c in calls:
        if c.index in reset_at:
            running = Counter()
            c.compacted = True
        for it in by_call.get(c.index, []):
            if it.phase == "in":
                running[it.kind] += it.tokens
        est = dict(running)
        dyn_actual = max(0, c.input_tokens - static)
        dyn_est = sum(est.values())
        scale = dyn_actual / dyn_est if dyn_est else 0
        bd = {k: round(est.get(k, 0) * scale) for k in CATS if k != "system"}
        bd["system"] = c.input_tokens - sum(bd.values())
        c.breakdown = bd
        for it in by_call.get(c.index, []):
            if it.phase == "out":
                running[it.kind] += it.tokens
    reads_rep = {}
    for p, lst in reads.items():
        if len(lst) < 2:
            continue
        seen: list[tuple] = []
        reread = 0.0
        for tok, (a, b) in lst:
            span = b - a + 1
            ov = 0
            for (sa, sb) in seen:
                lo, hi = max(a, sa), min(b, sb)
                if hi >= lo:
                    ov += hi - lo + 1
            reread += tok * min(1.0, ov / span)
            seen.append((a, b))
        reads_rep[p] = dict(reads=len(lst), tokens=sum(t for t, _ in lst), reread=round(reread))
    return Session(agent, title, cwd, model, started, window, calls, items, reads_rep, compactions)


def detect(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        for _ in range(20):
            line = f.readline()
            if not line:
                break
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            if o.get("type") in ("session_meta", "response_item", "event_msg", "turn_context"):
                return "codex"
            if o.get("type") in ("user", "assistant", "summary", "system") or "sessionId" in o:
                return "claude"
    raise SystemExit("Unrecognised log format (expected a Codex or Claude Code .jsonl session).")


def parse(path: str) -> Session:
    return parse_codex(path) if detect(path) == "codex" else parse_claude(path)
