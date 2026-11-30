# Safety & Privacy Architecture

Omarchy Offline Agent is engineered around **defense-in-depth**: both the fine-tuned model weights (trained with DPO safety refusal alignment) and the deterministic Python runtime harness enforce strict privacy and execution boundaries.

## 1. Zero Telemetry & Zero Personal Data in Public Weights
* The entire stack runs on `127.0.0.1` with zero outbound network calls—designed to work reliably in airplane mode or during broken Wi-Fi / DNS recovery.
* Public model weights (`lfm3-omarchy-v1.0-*.gguf` and LoRA adapters) contain no real usernames, hostnames, emails, SSH keys, credentials, or private machine traces.

## 2. Local-Only System Profiling (`< 2 KB`)
* Every session begins by calling `read_system_profile()`, which reads `~/.local/share/offline-agent/system-profile.md`.
* On first run, the tool returns `NOT_FOUND`. The agent asks permission to run safe read-only discovery commands (`uname`, `hyprctl version`, `omarchy version`, etc.) and writes a compact (`< 2048 bytes`) local-only Markdown snapshot via `write_system_profile()`.
* `write_system_profile()` runs a secret-pattern check and refuses to persist any text matching key, token, password, or credential patterns.

## 3. Deterministic Read-Only Allowlist & Secret Denylist
Every command passed to `run_readonly_cmd(command, reason)` is validated before execution by `validate_readonly_cmd()`:
* **Quote-Aware Pipeline Parser:** Splits commands on unquoted `|` only, validating every stage independently.
* **Blocked Shell Operators & Binaries:** Rejects output redirection (`>`, `>>`), `tee`, command chaining (`;`, backticks, `$(`), privilege escalation (`sudo`, `su`, `doas`), file mutation (`rm`, `mv`, `cp`, `chmod`, `chown`, `mkfs`, `dd`), process/power control (`kill`, `pkill`, `reboot`, `shutdown`), network fetchers (`curl`, `wget`), and mutating package operations (`pacman -S/-R/-U`).
* **Strict Subcommand Restrictions:**
  * `systemctl`: `status`, `is-active`, `is-enabled`, `list-units`, `list-unit-files`, `--failed`, `show`, `cat` only.
  * `pacman`: read-only queries (`-Q*`, `-Si`, `-Ss`) only.
  * `hyprctl`: `version`, `monitors`, `workspaces`, `clients`, `activewindow`, `configerrors`, `devices`, `layers`, `getoption` only.
  * `omarchy`: `version` and `plugin` only.
  * `ufw`: `status` only.
  * `tailscale`: `status`, `ip`, `version` only.
  * `nmcli`: blocks `up`, `down`, `add`, `delete`, `modify`, `connect`, `disconnect`, `reload`.
* **Secret Path & Keyword Denylist:** Blocks access to `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.netrc`, `.env`, `id_rsa`, `id_ed25519`, `id_ecdsa`, `authorized_keys`, `known_hosts`, browser profiles (`.mozilla`, `chromium`, `google-chrome`, `zen`, `Cookies`, `Login Data`), `/etc/shadow`, `/etc/gshadow`, `/etc/sudoers`, and secret/token/password/keyring queries.
* **Diagnostic Budget Cap:** Caps `run_readonly_cmd` at 2 calls per turn to prevent runaway diagnostic loops on CPU-bound hardware.

## 4. Explicit `[y/N]` Human-in-the-Loop Approval for All Changes
* Every write, config edit, service restart, package install, or `sudo` command must go through `propose_fix(commands, risk_level, rollback, explanation)`.
* The CLI prints the **risk level** (`low`, `medium`, `high`), **plain-English explanation**, **exact shell commands**, and a **concrete rollback command**, then waits for explicit `y` confirmation before executing anything.

## 5. Known Limitations
* The read-only allowlist is intentionally conservative; if a valid read-only diagnostic command is not allowlisted, the agent will either use an alternative allowlisted check or propose the command via `propose_fix`.
* Always review commands proposed in `propose_fix`—especially `medium` and `high` risk changes—before typing `y`.
