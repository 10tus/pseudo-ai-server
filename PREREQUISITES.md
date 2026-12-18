# Prerequisites

Tools, accounts, and requirements needed to deploy this self-hosted AI server. See [`STEPS.md`](STEPS.md) for the ordered setup.

## 1. Hardware & OS

- **Always-on PC** (Windows, macOS, or Linux) — runs Open WebUI and `ollama-proxy` in Docker. It can be off when not using the AI; everything becomes unreachable.
- **Client devices** — phone and/or laptop with Tailscale installed.
- **No GPU required on your PC** (inference runs on Modal's L40S GPU).
- **Router access** — only to verify no port forwarding is configured (no inbound ports needed).

## 2. Required software

| Tool | Version | Used for | Install |
|------|---------|----------|---------|
| **Docker Desktop** (includes `docker compose`) | latest | Runs `open-webui` and `ollama-proxy` containers | https://www.docker.com/products/docker-desktop/ |
| **Tailscale** | latest | Private mesh network (`100.x.x.x`) between PC and devices | https://tailscale.com/download |
| **Python** | 3.9+ | Runs the Modal CLI and `modal_ollama.py` | https://www.python.org/downloads/ |
| **pip** (bundled with Python) | latest | Installs the `modal` package | `python -m pip install --upgrade pip` |
| **Modal CLI** | latest | Pull models into the Volume and deploy the Server | `pip install modal` |
| **OpenSSL** (or Git Bash on Windows) | any | Generates `WEBUI_SECRET_KEY` (`openssl rand -hex 32`) | Usually bundled with Git for Windows |
| **Git** (optional) | latest | Clone/manage this repo | https://git-scm.com/downloads |

### Windows-specific

- **Git Bash** (or WSL) recommended for `openssl` and shell commands.
- Prefix Modal CLI commands with `PYTHONUTF8=1 PYTHONIOENCODING=utf-8` to avoid the `charmap` codec crash on CLI symbols (e.g. `✓`):
  ```bash
  PYTHONUTF8=1 PYTHONIOENCODING=utf-8 modal deploy modal_ollama.py
  ```
- **Windows Firewall rule** (if phone clients can't reach port 3000): allow inbound TCP 3000 on the `Tailscale` interface only — never on public networks. Example (run in PowerShell as Administrator):
  ```powershell
  New-NetFirewallRule -DisplayName "Open WebUI (Tailscale)" -Direction Inbound -Protocol TCP -LocalPort 3000 -InterfaceAlias "Tailscale" -RemoteAddress <client-tailscale-ip> -Action Allow
  ```

## 3. Accounts

| Account | Plan | Notes |
|---------|------|-------|
| **Tailscale** | Personal (free) | Sign in on the PC and all client devices with the **same** account. |
| **Modal** | Starter ($30/month free credit) | Required for `modal setup`, the Volume, and the GPU Server. |
| **Docker Hub / GHCR** | none | Images (`ghcr.io/open-webui/open-webui:main`, `nginx:alpine`, `ollama/ollama:0.40.23`) are public; Docker pulls them automatically. |

## 4. Credentials & secrets to create during setup

| Secret | Where it comes from | Goes in |
|--------|---------------------|---------|
| `WEBUI_SECRET_KEY` | `openssl rand -hex 32` | `~/open-webui/.env` |
| Modal Token ID / Secret | `modal setup` (stored in `~/.modal.toml`) | local config only |
| Modal **Proxy Token** (`wk-...` / `ws-...`) | Modal Dashboard → Settings → Proxy Tokens (**not** API Tokens `ak-`/`as-`) | `MODAL_PROXY_TOKEN` in `.env` |
| `MODAL_OLLAMA_URL` | Printed by `modal deploy modal_ollama.py` | `~/open-webui/.env` |

Combined proxy token format for `.env`: `MODAL_PROXY_TOKEN=wk-<token-id>.<ws-<token-secret>>`.

Never commit `.env`, `WEBUI_SECRET_KEY`, `MODAL_PROXY_TOKEN`, or Modal API keys — `.env` is gitignored.

## 5. Network & firewall requirements

- **Outbound HTTPS** from the PC to `modal.direct` (Modal Server) and container registries.
- **Tailscale UDP** outbound (for NAT traversal / WireGuard); no router port forwarding or inbound ports.
- **Inbound TCP 3000** allowed **only** from Tailscale peers (locked firewall rule as above).
- **Outbound connections** from `ollama-proxy` to `https://<workspace>--my-ai-ollama-ollamaserver.<region>.modal.direct`.

## 6. Pre-flight check

Run before starting `STEPS.md`:

```bash
docker --version          # Docker Desktop installed
docker compose version    # Compose v2 available
python --version          # Python 3.9+
pip show modal            # modal installed (or: pip install modal)
openssl version           # OpenSSL available (Git Bash on Windows)
tailscale version         # Tailscale installed
```

All six should return a version without errors. Then proceed to [`STEPS.md`](STEPS.md) Phase 0.
