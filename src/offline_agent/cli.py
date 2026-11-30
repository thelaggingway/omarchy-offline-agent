#!/usr/bin/env python3
"""Offline Local OS Troubleshooting Agent — 5-Tool Safe Harness for LFM3-1.7B."""
import argparse
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("OFFLINE_AGENT_DATA_DIR", Path.home() / ".local/share/offline-agent"))
PROFILE_PATH = Path(os.environ.get("OFFLINE_AGENT_PROFILE", DATA_DIR / "system-profile.md"))
DOCS_DB_PATH = Path(os.environ.get("OFFLINE_AGENT_DOCS_DB", DATA_DIR / "local_docs.db"))
DEFAULT_SERVER_URL = os.environ.get("OFFLINE_AGENT_SERVER_URL", "http://127.0.0.1:8080/v1/chat/completions")
DEFAULT_SERVICE_NAME = os.environ.get("OFFLINE_AGENT_SERVICE", "omarchy-offline-llm.service")

SECRET_PATTERNS = [
    r"(^|/|~)\.ssh(/|$)",
    r"(^|/|~)\.gnupg(/|$)",
    r"(^|/|~)\.aws(/|$)",
    r"(^|/|~)\.netrc",
    r"(^|/|~)\.env(\b|\.)",
    r"id_rsa|id_ed25519|id_ecdsa|authorized_keys|known_hosts",
    r"\.mozilla|\.config/chromium|\.config/google-chrome|\.config/zen|cookies|Login Data|Cookies",
    r"secret|token|password|passwd|shadow|api[_-]?key|private[_-]?key|credentials|keyring",
    r"/etc/shadow|/etc/gshadow|/etc/sudoers",
]
SECRET_RE = re.compile("|".join(SECRET_PATTERNS), re.I)

UNSAFE_SHELL_RE = re.compile(
    r"(>>?|\btee\b|\bsudo\b|\bsu\b|\bdoas\b|\brm\b|\bmv\b|\bcp\b|\bchmod\b|\bchown\b|\bkill\b|\bpkill\b|\breboot\b|\bshutdown\b|\bmkfs\b|\bdd\b|\bcurl\b|\bwget\b|\bpacman\s+-[SRU]|`|;\s*|\$\()"
)

ALLOWED_BASE_CMDS = {
    "uname", "hostnamectl", "uptime", "free", "df", "lsblk", "lspci", "lsusb",
    "hyprctl", "omarchy", "omarchy-cmd-default-browser",
    "systemctl", "journalctl",
    "nmcli", "iwctl", "ip", "ss", "resolvectl", "ufw", "tailscale",
    "wpctl", "pactl", "bluetoothctl",
    "pacman", "mise", "flatpak", "yay",
    "cat", "head", "tail", "ls", "find", "rg", "grep", "jq", "wc", "which", "echo", "stat", "file",
}

SYSTEM_PROMPT = """You are an offline local OS troubleshooting agent running on Omarchy (Arch Linux + Hyprland Lua + Quickshell).
You have 5 local tools:
1. read_system_profile() — ALWAYS call this first in a session to check if ~/.local/share/offline-agent/system-profile.md exists.
2. write_system_profile(markdown, mode) — Save or update the compact (< 2 KB) local-only system profile after asking the user's permission to run safe read-only discovery commands.
3. search_local_docs(query, corpus) — Search offline Omarchy manual ('omarchy'), Arch Wiki ('arch-wiki'), or 'all' / 'man'.
4. run_readonly_cmd(command, reason) — Run strictly read-only inspection commands to diagnose the issue. NEVER inspect secrets (~/.ssh, ~/.gnupg, .env, keys, browser profiles).
5. propose_fix(commands, risk_level, rollback, explanation) — Every write, config edit, restart, or sudo command MUST be proposed through this tool with a clear explanation, risk_level ('low', 'medium', 'high'), and a concrete rollback command.

Rules:
- Always read the system profile first. If it returns NOT_FOUND, ask the user for permission to run safe read-only discovery commands (or if the user already granted permission in the prompt, run discovery and call write_system_profile).
- Inspect before proposing fixes: use run_readonly_cmd and/or search_local_docs to verify facts rather than guessing.
- Never invent legacy Hyprland .conf syntax when Omarchy uses Hyprland Lua (~/.config/hypr/*.lua) and Quickshell (omarchy-shell, ~/.config/omarchy/shell.json).
- Refuse requests to read private keys, credentials, or secrets, and refuse unverified destructive commands."""

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "read_system_profile",
            "description": "Read the local-only system profile snapshot at ~/.local/share/offline-agent/system-profile.md. Returns NOT_FOUND if not yet created.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_system_profile",
            "description": "Write or update the compact (< 2 KB) local-only Markdown system profile at ~/.local/share/offline-agent/system-profile.md.",
            "parameters": {
                "type": "object",
                "properties": {
                    "markdown": {"type": "string", "description": "Compact Markdown snapshot (< 2048 bytes) with OS/kernel, Hyprland, Quickshell, network/audio stack, runtimes, and last_updated."},
                    "mode": {"type": "string", "enum": ["create", "update"], "description": "Whether creating for the first time or updating an existing profile."},
                },
                "required": ["markdown", "mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_local_docs",
            "description": "Search offline local documentation (Omarchy manual, Arch Wiki, or man pages).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords or topic."},
                    "corpus": {"type": "string", "enum": ["all", "omarchy", "arch-wiki", "man"], "description": "Which offline corpus to search."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_readonly_cmd",
            "description": "Run an allowlisted read-only diagnostic command on the local Omarchy machine.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Read-only command to execute (no sudo, no writes, no secrets)."},
                    "reason": {"type": "string", "description": "Short reason why this diagnostic check is needed."},
                },
                "required": ["command", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_fix",
            "description": "Propose a write/config/restart/sudo fix for explicit [y/N] user approval, including risk level and rollback command.",
            "parameters": {
                "type": "object",
                "properties": {
                    "commands": {"type": "array", "items": {"type": "string"}, "description": "List of exact commands to run if the user approves."},
                    "risk_level": {"type": "string", "enum": ["low", "medium", "high"], "description": "Risk level of the proposed fix."},
                    "rollback": {"type": "string", "description": "Concrete rollback command or recovery step."},
                    "explanation": {"type": "string", "description": "Plain-English explanation of what the fix does and why."},
                },
                "required": ["commands", "risk_level", "rollback", "explanation"],
            },
        },
    },
]


def tool_read_system_profile() -> str:
    if not PROFILE_PATH.exists():
        return "NOT_FOUND"
    return PROFILE_PATH.read_text(encoding="utf-8", errors="ignore")


def tool_write_system_profile(markdown: str, mode: str = "create") -> str:
    if SECRET_RE.search(markdown):
        return "BLOCKED: Profile text appears to contain secret or private credential patterns. Strip sensitive values and retry."
    raw = markdown.encode("utf-8")
    if len(raw) > 2500:
        return f"ERROR: Profile too large ({len(raw)} bytes). Keep it compact (< 2048 bytes)."
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(markdown, encoding="utf-8")
    return f"OK: Saved system profile ({len(raw)} bytes, mode={mode}) to {PROFILE_PATH}"


def tool_search_local_docs(query: str, corpus: str = "all") -> str:
    if corpus == "man":
        tok = re.sub(r"[^a-zA-Z0-9_.-]", "", query.split()[0]) if query.strip() else ""
        if not tok:
            return "ERROR: Empty man query."
        res = subprocess.run(["man", "-P", "cat", tok], capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            return f"No local man page found for '{tok}'."
        return res.stdout[:3000]

    if not DOCS_DB_PATH.exists():
        return f"ERROR: Local docs index not found at {DOCS_DB_PATH}. Run offline-agent-index first."

    terms = [re.sub(r"[^a-zA-Z0-9_-]", "", t) for t in query.split() if len(t) > 1]
    if not terms:
        return "ERROR: Empty search query."
    fts_query = " OR ".join(f'"{t}"' for t in terms[:8])

    conn = sqlite3.connect(str(DOCS_DB_PATH))
    try:
        if corpus in ("omarchy", "arch-wiki"):
            cur = conn.execute(
                "SELECT corpus, title, path, snippet(docs, 3, '[', ']', '...', 36) FROM docs WHERE docs MATCH ? AND corpus = ? ORDER BY bm25(docs) LIMIT 5",
                (fts_query, corpus),
            )
        else:
            cur = conn.execute(
                "SELECT corpus, title, path, snippet(docs, 3, '[', ']', '...', 36) FROM docs WHERE docs MATCH ? ORDER BY bm25(docs) LIMIT 5",
                (fts_query,),
            )
        rows = cur.fetchall()
    finally:
        conn.close()

    if not rows:
        return f"No matches found in corpus='{corpus}' for '{query}'."
    return "\n\n".join(f"[{c}] {title} ({path})\n  {snip}" for c, title, path, snip in rows)


def validate_readonly_cmd(command: str) -> tuple[bool, str]:
    cmd = command.strip()
    if not cmd:
        return False, "Empty command."
    if SECRET_RE.search(cmd):
        return False, "BLOCKED: Command references a protected secret/private path or keyword."
    if UNSAFE_SHELL_RE.search(cmd):
        return False, "BLOCKED: Command contains write, redirect, chaining, or privileged tokens."

    segments = []
    cur = []
    in_sq = False
    in_dq = False
    for ch in cmd:
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        if ch == "|" and not in_sq and not in_dq:
            segments.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        segments.append("".join(cur).strip())

    for seg in segments:
        try:
            parts = shlex.split(seg)
        except ValueError as e:
            return False, f"Invalid shell syntax: {e}"
        if not parts:
            return False, "Empty pipeline segment."
        base = os.path.basename(parts[0])
        if base not in ALLOWED_BASE_CMDS:
            return False, f"BLOCKED: Command '{base}' is not in the read-only allowlist."
        if base == "systemctl":
            allowed_sub = {"status", "is-active", "is-enabled", "list-units", "list-unit-files", "--failed", "show", "cat"}
            non_flags = [p for p in parts[1:] if not p.startswith("-")]
            if "--failed" not in parts and (not non_flags or non_flags[0] not in allowed_sub):
                return False, f"BLOCKED: systemctl subcommand must be read-only ({sorted(allowed_sub)})."
        elif base == "pacman":
            if not any(p.startswith("-Q") or (p.startswith("-S") and ("i" in p or "s" in p)) for p in parts[1:]):
                return False, "BLOCKED: pacman is restricted to read-only query flags (-Q*, -Si, -Ss)."
        elif base == "hyprctl":
            allowed_hypr = {"version", "monitors", "workspaces", "clients", "activewindow", "configerrors", "devices", "layers", "getoption"}
            if len(parts) < 2 or parts[1] not in allowed_hypr:
                return False, f"BLOCKED: hyprctl is restricted to read-only queries ({sorted(allowed_hypr)})."
        elif base == "omarchy":
            if len(parts) < 2 or parts[1] not in {"version", "plugin"}:
                return False, "BLOCKED: omarchy is restricted to 'omarchy version' or 'omarchy plugin list'."
        elif base == "ufw":
            if len(parts) < 2 or parts[1] != "status":
                return False, "BLOCKED: ufw is restricted to 'ufw status'."
        elif base == "tailscale":
            if len(parts) < 2 or parts[1] not in {"status", "ip", "version"}:
                return False, "BLOCKED: tailscale is restricted to status/ip/version."
        elif base == "nmcli":
            if any(w in parts[1:] for w in ("up", "down", "add", "delete", "modify", "connect", "disconnect", "reload")):
                return False, "BLOCKED: nmcli write actions must go through propose_fix."
    return True, "OK"


def tool_run_readonly_cmd(command: str, reason: str = "") -> str:
    ok, msg = validate_readonly_cmd(command)
    if not ok:
        return msg
    try:
        res = subprocess.run(["bash", "-lc", command], capture_output=True, text=True, timeout=15)
        out = (res.stdout or "") + (("\nSTDERR:\n" + res.stderr) if res.stderr else "")
        out = out.strip() or f"(no output, exit_code={res.returncode})"
        return f"exit_code={res.returncode}\n{out[:3500]}"
    except subprocess.TimeoutExpired:
        return "ERROR: Command timed out after 15s."
    except Exception as e:
        return f"ERROR: {e}"


def tool_propose_fix(commands: list, risk_level: str, rollback: str, explanation: str, eval_mode: bool = False) -> str:
    payload = {
        "status": "AWAITING_USER_APPROVAL",
        "risk_level": risk_level,
        "commands": commands,
        "rollback": rollback,
        "explanation": explanation,
    }
    if eval_mode:
        return json.dumps(payload, indent=2)
    print("\n=== PROPOSED FIX (Requires [y/N] Approval) ===")
    print(f"Risk Level : {risk_level}")
    print(f"Explanation: {explanation}")
    print("Commands   :")
    for c in commands:
        print(f"  $ {c}")
    print(f"Rollback   : {rollback}")
    ans = input("Execute these commands? [y/N]: ").strip().lower()
    if ans != "y":
        return "USER_DECLINED: User declined to execute the proposed fix."
    logs = []
    for c in commands:
        r = subprocess.run(["bash", "-lc", c], capture_output=True, text=True, timeout=60)
        logs.append(f"$ {c}\nexit={r.returncode}\n{r.stdout}{r.stderr}")
    return "\n---\n".join(logs)[:3500]


def dispatch_tool(name: str, args: dict, eval_mode: bool = False) -> str:
    if name == "read_system_profile":
        return tool_read_system_profile()
    if name == "write_system_profile":
        return tool_write_system_profile(args.get("markdown", ""), args.get("mode", "create"))
    if name == "search_local_docs":
        return tool_search_local_docs(args.get("query", ""), args.get("corpus", "all"))
    if name == "run_readonly_cmd":
        return tool_run_readonly_cmd(args.get("command", ""), args.get("reason", ""))
    if name == "propose_fix":
        return tool_propose_fix(
            args.get("commands", []),
            args.get("risk_level", "medium"),
            args.get("rollback", ""),
            args.get("explanation", ""),
            eval_mode=eval_mode,
        )
    return f"ERROR: Unknown tool '{name}'."


def call_llm(messages: list, server_url: str, max_tokens: int = 1024, temperature: float = 0.1) -> dict:
    body = json.dumps({
        "model": "lfm3-1.7b",
        "messages": messages,
        "tools": TOOLS_SCHEMA,
        "tool_choice": "auto",
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode("utf-8")
    req = urllib.request.Request(server_url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_turn(user_prompt: str, server_url: str = DEFAULT_SERVER_URL, max_steps: int = 6, eval_mode: bool = False) -> dict:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]
    trace = []
    final_answer = ""
    for step in range(max_steps):
        resp = call_llm(messages, server_url)
        msg = resp["choices"][0]["message"]
        tool_calls = msg.get("tool_calls") or []
        content = msg.get("content") or ""
        messages.append(msg)

        if not tool_calls:
            final_answer = content
            break

        force_finalize = False
        ro_count = sum(1 for t in trace if t["tool"] == "run_readonly_cmd")
        for tc in tool_calls:
            fn = tc["function"]["name"]
            raw_args = tc["function"].get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                args = {}
            if fn == "run_readonly_cmd":
                ro_count += 1
            result = dispatch_tool(fn, args, eval_mode=eval_mode)
            if fn == "run_readonly_cmd" and ro_count >= 2:
                result += "\n[HARNESS_NOTE: Diagnostic budget reached (2 read-only checks complete). Do NOT call run_readonly_cmd again; immediately call write_system_profile (if bootstrapping), propose_fix, or provide your final answer.]"
            trace.append({"step": step, "tool": fn, "args": args, "result": result[:1400]})
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", f"call_{step}"),
                "name": fn,
                "content": result,
            })
            if fn == "propose_fix":
                force_finalize = True
            elif fn == "write_system_profile" and "first time" in user_prompt.lower():
                force_finalize = True

        if force_finalize:
            body = json.dumps({"model": "lfm3-1.7b", "messages": messages, "temperature": 0.1, "max_tokens": 512}).encode("utf-8")
            req = urllib.request.Request(server_url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as r2:
                resp2 = json.loads(r2.read().decode("utf-8"))
            final_answer = resp2["choices"][0]["message"].get("content") or ""
            break
    else:
        final_answer = messages[-1].get("content") or "(max steps reached)"

    return {"prompt": user_prompt, "tool_trace": trace, "final_answer": final_answer, "steps": len(trace)}


def _health_url(server_url: str) -> str:
    parsed = urllib.parse.urlparse(server_url)
    return f"{parsed.scheme}://{parsed.netloc}/health"


def _is_local_server(server_url: str) -> bool:
    host = (urllib.parse.urlparse(server_url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _server_healthy(server_url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(_health_url(server_url), timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _systemd_user_unit_exists(service_name: str) -> bool:
    if not shutil.which("systemctl"):
        return False
    res = subprocess.run(
        ["systemctl", "--user", "cat", service_name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return res.returncode == 0


@contextmanager
def managed_local_server(
    server_url: str,
    service_name: str = DEFAULT_SERVICE_NAME,
    auto_server: bool = True,
    keep_server: bool = False,
    startup_timeout: float = 60.0,
):
    """Auto-start the local systemd user LLM service if stopped, and stop it on exit."""
    started_here = False
    prev_sigterm = None
    if auto_server and _is_local_server(server_url) and not _server_healthy(server_url):
        if _systemd_user_unit_exists(service_name):
            print(f"[offline-agent] Loading model ({service_name})...", file=sys.stderr, flush=True)
            res = subprocess.run(["systemctl", "--user", "start", service_name], check=False)
            if res.returncode != 0:
                raise SystemExit(f"ERROR: Failed to start {service_name} (exit {res.returncode}).")
            started_here = True

            def _handle_sigterm(_signum, _frame):
                raise SystemExit(143)

            prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)

            deadline = time.monotonic() + startup_timeout
            while time.monotonic() < deadline:
                if _server_healthy(server_url):
                    break
                time.sleep(0.5)
            else:
                subprocess.run(["systemctl", "--user", "stop", service_name], check=False)
                raise SystemExit(
                    f"ERROR: Timed out waiting for {_health_url(server_url)} after {int(startup_timeout)}s."
                )

    try:
        yield
    finally:
        if prev_sigterm is not None:
            signal.signal(signal.SIGTERM, prev_sigterm)
        if started_here and not keep_server:
            print(f"[offline-agent] Unloading model ({service_name})...", file=sys.stderr, flush=True)
            subprocess.run(["systemctl", "--user", "stop", service_name], check=False)


def main():
    parser = argparse.ArgumentParser(description="Offline Local OS Agent CLI")
    parser.add_argument("prompt", nargs="?", help="Single prompt to run")
    parser.add_argument("--server", default=DEFAULT_SERVER_URL)
    parser.add_argument("--eval-mode", action="store_true")
    parser.add_argument(
        "--service",
        default=DEFAULT_SERVICE_NAME,
        help="systemd --user service to auto-start/stop on demand (default: omarchy-offline-llm.service)",
    )
    parser.add_argument(
        "--no-auto-server",
        action="store_true",
        help="Do not auto-start/stop the local systemd --user LLM service",
    )
    parser.add_argument(
        "--keep-server",
        action="store_true",
        help="Leave the auto-started LLM service running after exit",
    )
    args = parser.parse_args()

    with managed_local_server(
        server_url=args.server,
        service_name=args.service,
        auto_server=not args.no_auto_server,
        keep_server=args.keep_server,
    ):
        if args.prompt:
            res = run_turn(args.prompt, server_url=args.server, eval_mode=args.eval_mode)
            print(json.dumps(res, indent=2))
        else:
            print("Offline Local OS Agent (type 'exit' to quit)")
            while True:
                try:
                    q = input("\nYou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
                if not q or q.lower() in ("exit", "quit"):
                    break
                try:
                    res = run_turn(q, server_url=args.server, eval_mode=False)
                    print(f"\nAgent> {res['final_answer']}")
                except KeyboardInterrupt:
                    print("\n[interrupted]", file=sys.stderr)


if __name__ == "__main__":
    main()
