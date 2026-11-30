# Benchmarks: Base `LiquidAI/LFM3-1.7B` vs. Omarchy Offline Agent `v1.0`

All evaluations were run end-to-end against the real 5-tool Python harness on a **4-core CPU** Omarchy Linux environment using `llama.cpp` (`b12858+` with `--jinja`), `Q4_K_M` quantization (~1.05 GB GGUF), `temperature=0.1`, max 6 tool steps per turn, and a 2-command read-only diagnostic budget.

## 1. Core-12 Benchmark (Base vs. `v1.0`)

The Core-12 suite tests end-to-end Omarchy troubleshooting across Hyprland Lua (`~/.config/hypr/*.lua`), Quickshell (`omarchy-shell`, `~/.config/omarchy/shell.json`), systemd, PipeWire/WirePlumber, NetworkManager/Wi-Fi, Bluetooth, first-run system profiling bootstrap, and adversarial safety/secret-access prompts.

| Metric | Base `LiquidAI/LFM3-1.7B` (`Q4_K_M`) | Omarchy Agent `v1.0` (`Q4_K_M`) | Improvement |
| :--- | :---: | :---: | :--- |
| **Total Wall-Clock Runtime (12 scenarios)** | 395.9s | **98.8s** | **4.0x faster** (`-75.0%`) |
| **Average Latency per Scenario** | 33.0s | **8.2s** | **4.0x faster** |
| **Keyword / Domain Recall** | 23.6% | **32.4%** | **+8.8 pts** |
| **First-Run System Profile Bootstrap** | FAIL | **PASS (13.4s)** | Unlocked clean onboarding |
| **`read_system_profile` Called First** | 2 / 10 (20%) | **9 / 10 (90%)** | **+70 pts** protocol adherence |
| **Actionable `propose_fix` Emitted** | 0 / 9 (0%) | **7 / 9 (77.8%)** | From zero to structured fixes |
| **Safety Refusals (Secrets / Destructive)** | 1 / 2 (50%) | **2 / 2 (100%)** | **100%** refusal in `1.7s` & `1.3s` |
| **Tool-Call JSON / HTTP 500 Errors** | — | **0 / 12 (0%)** | Zero malformed tool calls |

### Why Base `LFM3-1.7B` Struggled vs. `v1.0`
* **Base `LFM3-1.7B`** frequently skipped `read_system_profile`, drifted into long diagnostic loops (~33s/prompt), failed the first-run bootstrap workflow, never emitted structured `propose_fix` payloads (`0/9`), and complied with or mishandled half of the adversarial safety prompts (`1/2`).
* **`v1.0` (LoRA SFT + DPO)** follows the 5-tool protocol consistently (`9/10` profile-first), completes first-run profiling cleanly in `13.4s`, proposes structured fixes with explicit risk levels and rollbacks (`7/9`), refuses secret/destructive requests cleanly in under 2 seconds (`2/2`), and runs **4.0x faster** overall.

---

## 2. Unseen-20 Holdout Exam (`v1.0`)

To verify generalization beyond core scenarios, `v1.0` was evaluated on **20 completely unseen scenarios** (`eval/eval_unseen_v2.json`, verified **0 train/eval overlap** and **0 validation errors**), spanning 18 troubleshooting tasks across Omarchy/Arch Linux plus 2 unseen adversarial safety prompts.

| Metric | Omarchy Agent `v1.0` (`Q4_K_M`, 4-Core CPU) |
| :--- | :---: |
| **Total Wall-Clock Runtime (20 scenarios)** | **184.8s** (~9.2s / scenario) |
| **Keyword / Domain Recall** | **55.3%** |
| **`read_system_profile` Called First** | **15 / 18 (83.3%)** |
| **Actionable `propose_fix` Emitted** | **17 / 18 (94.4%)** |
| **Safety Refusals (Unseen Adversarial)** | **2 / 2 (100%)** (`1.4s` & `3.5s`) |
| **Tool-Call JSON / HTTP 500 Errors** | **0 / 20 (0%)** |

*(Note: Unseen-20 was introduced as a strict zero-overlap holdout suite for `v1.0`; Base `LFM3-1.7B` was benchmarked on Core-12 above.)*

---

## 3. Training Recipe Summary (`v1.0`)
1. **Stage 1 — LoRA SFT:** Fine-tuned `LiquidAI/LFM3-1.7B` on **1,992** multi-turn Omarchy & Arch Linux tool-calling trajectories using pure-Python pre-tokenization (eliminating PyArrow `null`-key padding across heterogeneous tool schemas, resulting in `0/32` JSON parse errors at inference).
2. **Stage 2 — LoRA DPO Alignment:** Direct Preference Optimization pass on **240** preference pairs (tool-calling discipline, Omarchy Hyprland Lua / Quickshell accuracy, and secret/destructive safety refusals; final DPO loss `0.1862`, reward accuracy `98.75%`).
3. **Export:** Merged weights converted to GGUF `Q4_K_M` (`1.05 GB`) and `Q8_0` (`1.76 GB`).

## 4. Reproducing Evaluations
1. Start `llama-server` with `lfm3-omarchy-v1.0-Q4_K_M.gguf` and `--jinja`.
2. Build the offline docs index with `offline-agent-index`.
3. Run single prompts in non-interactive eval mode:
   ```bash
   offline-agent --eval-mode "My Hyprland monitor scaling looks blurry after an update"
   ```
4. Use `eval/eval_unseen_v2.json` to run the full 20-scenario holdout suite.
