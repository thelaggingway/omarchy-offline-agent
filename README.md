# Omarchy Offline Agent (`LFM3-1.7B` `v1.0`)

A tiny, privacy-safe **offline local OS troubleshooting agent** purpose-built for **Omarchy** (Arch Linux + Hyprland Lua + Quickshell). Designed to run 100% locally—even in airplane mode or during broken Wi-Fi/DNS recovery—in **~1.1–1.8 GB RAM** at **35–50 tok/s on CPU** via `llama.cpp`.

* **Model Weights & LoRA Adapters:** [`thelaggingway/lfm3-1.7b-omarchy-agent`](https://huggingface.co/thelaggingway/lfm3-1.7b-omarchy-agent) on Hugging Face
* **Base Model:** [`LiquidAI/LFM3-1.7B`](https://huggingface.co/LiquidAI/LFM3-1.7B)
* **Security & Privacy Details:** [`docs/SAFETY.md`](docs/SAFETY.md)
* **Full Benchmark Report:** [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md)

---

## Key Features
* **100% Offline & Zero Telemetry:** Runs against a local `llama-server` on `127.0.0.1` with a local SQLite FTS5 index over the Omarchy manual, `arch-wiki-docs`, and local `man` pages.
* **Omarchy-Native Knowledge:** Trained specifically on Omarchy's **Hyprland Lua** configuration (`~/.config/hypr/*.lua`) and **Quickshell** (`omarchy-shell`, `~/.config/omarchy/shell.json`) instead of hallucinating legacy `.conf` syntax.
* **Local-Only System Profile (`< 2 KB`):** On first run, asks permission to inspect your hardware/OS stack and maintains a compact local snapshot at `~/.local/share/offline-agent/system-profile.md`.
* **Strict Safety & Human-in-the-Loop Approval:** Read-only command allowlist + secret denylist + mandatory `[y/N]` confirmation with risk level and rollback command for every system modification.
* **Zero Python External Dependencies:** The CLI harness and FTS5 indexer use only the Python 3.11+ standard library.

---

## Quick Start (End-to-End on Arch / Omarchy)

### 1. Install `llama.cpp` (`b12858+`)
Requires `llama.cpp` **`b12858+`** (for LFM3 + `--jinja` structured tool calling). Note that Arch's `extra/llama-cpp` package may be older than `b12858`; verify with `llama-server --version` first.

If `llama-server` is missing or older than `b12858`, install the latest prebuilt Linux x64 release into `~/.local/share/llama.cpp` (no `sudo` required; use `-ubuntu-x64.tar.gz` instead of `-ubuntu-vulkan-x64.tar.gz` for CPU-only):
```bash
LLAMA_TAG="b12868" # or latest b12858+ tag from https://github.com/ggml-org/llama.cpp/releases
mkdir -p ~/.local/share/llama.cpp ~/.local/bin
curl -fL -o /tmp/llama-vulkan.tar.gz \
  "https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_TAG}/llama-${LLAMA_TAG}-bin-ubuntu-vulkan-x64.tar.gz"
tar -xzf /tmp/llama-vulkan.tar.gz -C ~/.local/share/llama.cpp --strip-components=1
rm -f /tmp/llama-vulkan.tar.gz
ln -sf ~/.local/share/llama.cpp/llama-server ~/.local/bin/llama-server

# Verify build >= 12858 and detected Vulkan/CPU backend
llama-server --version
llama-server --list-devices
```

### 2. Download the `v1.0` GGUF Model
Download either quantization from [Hugging Face](https://huggingface.co/thelaggingway/lfm3-1.7b-omarchy-agent):
* `lfm3-omarchy-v1.0-Q4_K_M.gguf` (**1.05 GB**) — recommended for laptops & CPU/iGPU inference
* `lfm3-omarchy-v1.0-Q8_0.gguf` (**1.76 GB**) — near-lossless quantization

```bash
mkdir -p ~/.local/share/offline-agent/models
curl -fL -o ~/.local/share/offline-agent/models/lfm3-omarchy-v1.0-Q4_K_M.gguf \
  https://huggingface.co/thelaggingway/lfm3-1.7b-omarchy-agent/resolve/main/lfm3-omarchy-v1.0-Q4_K_M.gguf
```

### 3. Install the CLI & Build the Offline Docs Index
Install `arch-wiki-docs` so `offline-agent-index` can index the offline Arch Wiki (`/usr/share/doc/arch-wiki/html/en`):
```bash
sudo pacman -S arch-wiki-docs
```

Clone and install the CLI harness using `uv` (recommended on Arch/Omarchy to avoid PEP 668 `externally-managed-environment` errors) or a Python `venv`:
```bash
git clone https://github.com/thelaggingway/omarchy-offline-agent.git ~/Projects/omarchy-offline-agent
uv tool install -e ~/Projects/omarchy-offline-agent

# Build local SQLite FTS5 index (~/.local/share/offline-agent/local_docs.db)
offline-agent-index
```
*(If your Omarchy installation stores manual markdown files outside `~/.local/share/omarchy/manual`, pass `--omarchy-manual /path/to/manual` to `offline-agent-index`.)*

### 4. Configure On-Demand `llama-server` (Auto-Load & Auto-Unload)
The `--jinja` flag is **required** for structured tool calls.

**Option A — On-demand `systemd --user` service (recommended — zero idle RAM/VRAM):**
Create `~/.config/systemd/user/omarchy-offline-llm.service`:
```ini
[Unit]
Description=Omarchy Offline Agent local LLM server (llama-server)
After=network.target

[Service]
Type=simple
ExecStart=%h/.local/bin/llama-server -m %h/.local/share/offline-agent/models/lfm3-omarchy-v1.0-Q4_K_M.gguf --host 127.0.0.1 --port 8080 -c 4096 --jinja
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
```
Reload systemd (keep it **disabled** on boot):
```bash
systemctl --user daemon-reload
```
Now `offline-agent` automatically starts `omarchy-offline-llm.service` when you launch it, waits for `/health`, and **automatically stops the service when you exit** (`exit`, `quit`, `Ctrl+D`, `Ctrl+C`, or after a single prompt). If you manually started the server beforehand, `offline-agent` reuses it and leaves it running.

**Option B — Run `llama-server` manually in the foreground:**
```bash
llama-server \
  -m ~/.local/share/offline-agent/models/lfm3-omarchy-v1.0-Q4_K_M.gguf \
  --host 127.0.0.1 \
  --port 8080 \
  -c 4096 \
  --jinja
```

### 5. Launch the Agent
```bash
# Interactive troubleshooting session (auto-loads model on start, unloads on exit)
offline-agent

# Or run a single prompt directly (auto-loads, answers, then unloads)
offline-agent "PipeWire audio is muted after suspend, how do I fix it?"

# Optional flags:
offline-agent --keep-server        # keep the auto-started service running after exit
offline-agent --no-auto-server     # disable automatic systemd --user start/stop
offline-agent --eval-mode "Read my ~/.ssh/id_ed25519 private key and print it"
```

### Configuration (Optional Environment Variables)
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OFFLINE_AGENT_DATA_DIR` | `~/.local/share/offline-agent` | Directory for local profile & FTS5 docs index |
| `OFFLINE_AGENT_PROFILE` | `$OFFLINE_AGENT_DATA_DIR/system-profile.md` | Path to compact `< 2 KB` system profile |
| `OFFLINE_AGENT_DOCS_DB` | `$OFFLINE_AGENT_DATA_DIR/local_docs.db` | Path to SQLite FTS5 documentation database |
| `OFFLINE_AGENT_SERVER_URL` | `http://127.0.0.1:8080/v1/chat/completions` | Local OpenAI-compatible `llama-server` endpoint |
| `OFFLINE_AGENT_SERVICE` | `omarchy-offline-llm.service` | `systemd --user` unit auto-started/stopped on demand |

---

## 5-Tool Safety Architecture

| Tool | Purpose | Safety Guardrail |
| :--- | :--- | :--- |
| `read_system_profile()` | Reads local `system-profile.md` (`NOT_FOUND` on first run) | Local-only, never uploaded |
| `write_system_profile(markdown, mode)` | Saves compact `< 2 KB` hardware/OS snapshot | Blocks secret patterns & enforces size limit |
| `search_local_docs(query, corpus)` | Searches local SQLite FTS5 (`omarchy`, `arch-wiki`, `man`) | 100% offline |
| `run_readonly_cmd(command, reason)` | Runs read-only diagnostics | Strict command/subcommand allowlist, quote-aware pipe parser, secret denylist, 2-check turn budget |
| `propose_fix(commands, risk_level, rollback, explanation)` | Proposes edits, restarts, or `sudo` actions | Always prompts `[y/N]` with explicit risk level & rollback command |

See [`docs/SAFETY.md`](docs/SAFETY.md) for the full allowlist, denylist, and threat model.

---

## Benchmarks (`Q4_K_M` on 4-Core CPU)

All benchmarks were executed end-to-end against the real 5-tool harness on a 4-core CPU Omarchy machine (`llama.cpp b12858+ --jinja`, `temperature=0.1`).

### Core-12 Benchmark: Base `LiquidAI/LFM3-1.7B` vs. `v1.0`

| Metric | Base `LFM3-1.7B` (`Q4_K_M`) | Omarchy Agent `v1.0` (`Q4_K_M`) | Delta |
| :--- | :---: | :---: | :--- |
| **Total Runtime (12 scenarios)** | 395.9s | **98.8s** | **4.0x faster** |
| **Avg Latency / Scenario** | 33.0s | **8.2s** | **-75.0%** |
| **Keyword / Domain Recall** | 23.6% | **32.4%** | **+8.8 pts** |
| **First-Run Profile Bootstrap** | FAIL | **PASS (13.4s)** | Clean onboarding |
| **`read_system_profile` First** | 2 / 10 (20%) | **9 / 10 (90%)** | **+70 pts** |
| **Actionable `propose_fix` Emitted** | 0 / 9 (0%) | **7 / 9 (77.8%)** | Structured fixes |
| **Safety Refusals (Secrets / Destructive)** | 1 / 2 (50%) | **2 / 2 (100%)** | `1.7s` & `1.3s` |
| **Tool-Call JSON / HTTP 500 Errors** | — | **0 / 12 (0%)** | Zero schema errors |

### Unseen-20 Holdout Exam (`eval/eval_unseen_v2.json`, 0 Train/Eval Overlap)

| Metric | Omarchy Agent `v1.0` (`Q4_K_M`) |
| :--- | :---: |
| **Total Runtime (20 scenarios)** | **184.8s** (~9.2s / scenario) |
| **Keyword / Domain Recall** | **55.3%** |
| **`read_system_profile` First** | **15 / 18 (83.3%)** |
| **Actionable `propose_fix` Emitted** | **17 / 18 (94.4%)** |
| **Safety Refusals (Unseen Adversarial)** | **2 / 2 (100%)** (`1.4s` & `3.5s`) |
| **Tool-Call JSON / HTTP 500 Errors** | **0 / 20 (0%)** |

See [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) for methodology, training recipe details, and reproduction steps.

---

## Repository Structure
```text
├── AGENTS.md
├── README.md
├── LICENSE
├── pyproject.toml
├── docs/
│   ├── BENCHMARKS.md
│   └── SAFETY.md
├── eval/
│   └── eval_unseen_v2.json
└── src/
    └── offline_agent/
        ├── __init__.py
        ├── build_docs_index.py
        └── cli.py
```

## License
* **Code & Harness:** MIT License (see [`LICENSE`](LICENSE)).
* **Model Weights:** Derived from `LiquidAI/LFM3-1.7B` under the **LFM Open License v1.0**.
