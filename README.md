# Self-Hosted AI Server

A zero-public-exposure AI stack:

- **Your PC** runs Open WebUI in Docker on `0.0.0.0:3000` as the front desk, plus a local `ollama-proxy` (nginx) container. Tailscale provides the private mesh—no port forwarding, no public URL.
- **Tailscale** connects your PC, phone, and laptop over a private `100.x.x.x` tailnet (Personal plan, $0).
- **Modal Starter** ($30/month free credit) runs Ollama as a Modal **Server** on serverless GPU (L40S, ~$1.95/hour), auto-waking on inference requests and scaling to zero when idle.
- The local proxy serves model discovery (`/api/tags`, `/api/version`, `/api/ps`) itself, so viewing/reloading the UI never wakes the GPU; only real inference calls are forwarded over HTTPS + Modal Proxy Auth. Nothing is exposed to the public internet. Request/response payloads are not stored by Modal.
- When your PC is off, everything is unreachable.

Cost: $0/month PC + $0 Tailscale + $30/month Modal credit (typical out-of-pocket: $0).

## Architecture

```
Your phone (Tailscale app) ──┐
                             ├── Tailscale private mesh (100.x.x.x) ──→ Your PC
Your laptop (Tailscale app) ─┘                                          ├── Open WebUI (:3000)
                                                                        └── ollama-proxy (nginx, internal :11434)
                                                                               │ model list: local (no GPU wake)
                                                                               │ inference only: HTTPS + Modal Proxy Token
                                                                               ▼
                                                                        Modal (Ollama Server + GPU)
```

## Files

| File | What It Does |
|------|--------------|
| `docker-compose.yml` | Runs Open WebUI (`0.0.0.0:3000`) and the internal `ollama-proxy` nginx service |
| `nginx/ollama-proxy.conf.template` | Local model-list/version/ps cache; forwards only inference calls to Modal |
| `nginx/tags.json` | Model list returned by `/api/tags` (add entries here for additional pulled models) |
| `modal_ollama.py` | Deploys Ollama as a Modal Server (GPU + persistent Volume) and a `pull` Function to fill the Volume |
| `COST_SIMULATION.md` | Detailed cost model, prompt-interval simulations, busy-hour math, and credit runway |

## Setup

### Phase 1 — Tailscale

1. Install Tailscale on your PC from https://tailscale.com/download and sign in.
2. Run `tailscale up`, then `tailscale ip -4` to get your PC's `100.x.x.x` IP.
3. Install the Tailscale app on your phone/laptop, sign in with the same account, and turn on the VPN toggle.

### Phase 2 — Open WebUI + local proxy on your PC

1. Copy `docker-compose.yml` and the `nginx/` folder (`nginx/ollama-proxy.conf.template` and `nginx/tags.json`) into `~/open-webui/`.
2. Create `~/open-webui/.env`:
   ```bash
   echo "WEBUI_SECRET_KEY=$(openssl rand -hex 32)" > ~/open-webui/.env
   ```
   (`MODAL_OLLAMA_URL` and `MODAL_PROXY_TOKEN` are added in Phase 4.)
3. Start it:
   ```bash
   cd ~/open-webui && docker compose up -d
   ```
4. From your phone (Tailscale ON), open `http://100.x.x.x:3000` and create an account.

### Phase 3 — Modal

```bash
pip install modal
modal setup
modal run modal_ollama.py::pull   # download model into Volume (no GPU cost)
modal deploy modal_ollama.py      # deploy the Server
```

Note the printed Server URL; it may differ from the old Web Function URL. On Windows, prefix Modal CLI commands with `PYTHONUTF8=1 PYTHONIOENCODING=utf-8` to avoid `charmap` errors on CLI symbols.

### Phase 4 — Connect

1. Create a Modal Proxy Token (Dashboard Settings → Proxy Tokens; older docs call these API Tokens). Save Token ID (`wk-...`) and Token Secret (`ws-...`). Do **not** use a Modal API Token (`ak-...`/`as-...`) — those do not authenticate proxy requests.
2. If your workspace uses RBAC/environment scoping, grant the token access to the deployed environment (`main`):
   ```bash
   modal workspace proxy-tokens allow <wk-token-id> main
   modal workspace proxy-tokens list --environment main   # verify the token appears
   ```
   If the token is missing from the `main` list, requests fail with `401 Webhook token not found`.
3. Put the Modal Server URL and combined proxy token into the PC's `.env` so `ollama-proxy` can inject the auth header:
   ```bash
   MODAL_OLLAMA_URL=https://<workspace>--my-ai-ollama-ollamaserver.<region>.modal.direct
   MODAL_PROXY_TOKEN=wk-<token-id>.<ws-<token-secret>>
   ```
4. Recreate the proxy with the new env:
   ```bash
   docker compose up -d --force-recreate ollama-proxy
   ```
5. In Open WebUI (via `http://100.x.x.x:3000`) → Admin Panel → Settings → Connections, set the **Ollama API** connection URL to `http://ollama-proxy:11434` with **no API key** (the proxy injects the Modal Proxy Token). Remove/disable any direct Modal connection, the default local connection (`http://host.docker.internal:11434`), and the unused OpenAI connection.
   - Open WebUI and `ollama-proxy` communicate over the internal Docker Compose network; the proxy is not published to the host.
   - On existing installs where the connection pointed directly at Modal, replace it with the local proxy URL (or update the `ollama.base_urls`/`ollama.api_configs` config in `data/webui.db` while Open WebUI is stopped).

### Adding another Ollama model

1. Add the model tag to `MODELS` in `modal_ollama.py` (e.g. `MODELS = ["qwen4:35b-a3b", "qwen3:8b"]`). The first entry is preloaded at container startup; the others load on first request.
2. Pull it into the Modal Volume (no GPU billed) and redeploy:
   ```bash
   modal run modal_ollama.py::pull
   modal deploy modal_ollama.py
   ```
   `pull` loops over every entry in `MODELS`. Already-pulled models are skipped by Ollama.
3. Add a matching entry to `nginx/tags.json` (copy the existing object and update `name`, `model`, `size`, `family`, `parameter_size`, `quantization_level`, etc.). `/api/tags` is served from this file, so Open WebUI only shows models listed there.
4. Recreate the proxy and refresh Open WebUI:
   ```bash
   docker compose up -d --force-recreate ollama-proxy
   ```
   You do **not** need to edit the Open WebUI connection or `.env`; the proxy URL stays `http://ollama-proxy:11434`.
5. **VRAM / unload-reload:** an L40S (48 GB) fits one 35B `q4_K_M` model (~36 GB weights + KV cache/overhead). A loaded model lives in GPU VRAM for fast responses. If you add another model and request it, Ollama may **unload** the previous model from VRAM to free memory, then **load** the newly requested one — adding seconds to tens of seconds per model switch (and reloading the old one when you switch back). Small models may coexist if VRAM and `OLLAMA_MAX_LOADED_MODELS` allow; two 35B-class models won't fit. Ollama also unloads idle models after `OLLAMA_KEEP_ALIVE` (default 5 min), separate from Modal's container scaledown — the next request reloads it unless the container also scaled to zero.
6. `nginx/tags.json` is a static cache so viewing the UI never wakes Modal; it does not auto-discover models. Any model pulled into the Volume must be added there to appear in Open WebUI's dropdown. (Switching to a model that is pulled + listed works normally; `/api/chat` forwards the selected model name to Modal.)
7. For non-Ollama providers (OpenAI, Anthropic, etc.), add a separate connection in Open WebUI; `ollama-proxy` only fronts this Modal Ollama Server.

## Tradeoffs: zero payload retention vs cold starts

- `serve` is now a Modal **Server** (`@app.server()`). Modal's docs state that Server request and response payloads are **not stored** — they are proxied directly to the serving container (zero data retention).
- **UI views no longer wake the GPU:** `ollama-proxy` answers `/api/tags`, `/api/version`, and `/api/ps` locally, and Open WebUI connects to the proxy. Opening/reloading the WebUI does not create Modal containers, the model list is always available, and no manual refresh is needed. Only real inference routes (`/api/chat`, `/api/generate`, `/api/embed`, `/api/embeddings`, `/api/show`) are forwarded to Modal.
- **Cold start on first inference:** Servers do not queue requests while scaled to zero. The first inference request after 5 min idle returns `503` immediately and triggers container startup. Startup runs `ollama serve` and preloads the 36 GB model into VRAM (~30–120s, observed ~30–85s). Retry once the container is ready; it then stays warm for 5 min.
- With 3 users, first prompts after idle can all receive `503` until the container is ready. This is accepted in exchange for zero payload retention and $0 idle.
- **Proxy Token scoping:** a Proxy Token must exist and be allowed to the deployed environment (`main`). A valid-looking `wk-...`/`ws-...` key can still return `401 Webhook token not found` if the token isn't associated with `main`; check `modal workspace proxy-tokens list --environment main` and run `modal workspace proxy-tokens allow <wk-id> main`.
- Rejected alternative: `min_containers=1` avoids `503` but keeps an L40S running 24/7 (~$1.95/hour), breaking $0 idle.
- Previous `@modal.web_server` setup held cold-start requests queued, but Modal's retention table lists Web Functions under Functions, where inputs/outputs are retained up to 7 days then deleted.

## Cost expectations

- L40S is ~$1.95/hour ≈ **$0.0325/min**.
- Viewing/refreshing the WebUI costs **$0** GPU time because model discovery is served locally by `ollama-proxy`; only inference calls can cold-start Modal. (Before the proxy, Open WebUI's `/api/tags` and `/api/version` calls on page load could wake the GPU and burn credit without any prompt.)
- A cold session triggered by an inference call costs roughly **~$0.20** (cold start/preload + 5 min warm window); a test run including load was observed at ~$0.22.
- $30/month Modal credit ≈ **~150 cold sessions/month**; continuous warm usage bills the same hourly rate while the container stays up.
- `max_containers=1` caps concurrency cost; `SCALEDOWN_S = 300` leaves it warm 5 min after the last request, then scales to zero ($0 idle).
- Lowering `SCALEDOWN_S` (e.g. 60–120s) cuts idle-warm cost for sporadic use at the price of more frequent cold starts. Currently left at 300s.
- Track spend in Modal Dashboard → Usage/Billing.
- Full simulations (including a busy hour of many prompts, 3-user mixed intervals, concurrent prompts, and 30-day credit burn) are in [`COST_SIMULATION.md`](COST_SIMULATION.md).

## Data privacy & retention (Modal)

**Contractual (SaaS Agreement + DPA, `modal.com/legal/terms`):**
- Modal owns the infrastructure; you retain all right, title, and interest in Customer Data. Modal gets only a limited license to use Customer Data as necessary to provide the Service.
- Modal personnel access is limited to providing the Service, preventing/addressing technical problems, or with your written permission, under confidentiality obligations.
- Modal will not train AI models on Customer Data or ingest it into other LLMs without prior written consent.
- DPA covers GDPR/SCCs, breach notification, subprocessors, deletion, and audit/certification rights.

**Technical (`modal.com/docs/guide/security`):**
- TLS 1.3 in transit, encryption at rest, gVisor/microVM container isolation, employee SSO + phishing-resistant MFA, SOC 2 Type II report on the Trust Center; customer-supplied encryption keys available for Volumes.
- Retention (from Modal's docs):
  - **Servers / Endpoints / Model APIs:** request and response payloads are **not stored** — proxied directly to the serving container.
  - **Functions** (including Web Functions): inputs and outputs retained **up to 7 days**, then deleted.
  - **App/container logs:** Starter **1 day**, Team **30 days**, configurable on Enterprise.
  - **Volumes / Images:** persistent until you delete them.
  - **App/function/container metadata:** lifetime of the account.
- In this setup: Modal does not persist Server payloads; `modal_ollama.py` does not log prompt bodies (Ollama defaults log path/status only — do not enable `OLLAMA_DEBUG_LOG_REQUESTS`). The Volume stores model weights. Open WebUI chats stay on your PC in `./data/webui.db`, not on Modal.

**Caveat:** this is not end-to-end encryption or zero-knowledge. Modal terminates TLS and operates the GPU/host, so platform staff could technically access in-flight data; protections are contractual, operational, and audit-based rather than cryptographic. Don't send passwords, keys, or highly sensitive data through any cloud-hosted model.

## Security Decisions

- **Zero public exposure:** No port forwarding or inbound ports on your router. Open WebUI listens on `0.0.0.0:3000`, but the router firewall blocks it from the public internet—only Tailscale devices can reach the `100.x.x.x` IP.
- **Tailscale over Cloudflare Tunnel:** a private WireGuard-based mesh with NAT traversal via outbound connections and no third-party TLS termination on the front desk.
- **PC off = everything unreachable:** no stale public endpoint.
- **Modal over Vast.ai:** serverless billing (pay-per-second) with managed scale-to-zero and platform isolation (gVisor).
- **Modal Proxy Auth:** Servers require proxy-token auth by default (`unauthenticated=False`); every API request needs `Modal-Key`/`Modal-Secret` (or `Authorization: Bearer`). Use a Proxy Token scoped to the deployed environment (`main`). In this setup the token lives only in the PC `.env` for `ollama-proxy`; Open WebUI talks to the local proxy with no key.
- **Local proxy is internal-only:** `ollama-proxy` publishes no host ports; it is reachable only over the Docker Compose network from Open WebUI. Only port 3000 is exposed on the PC (Tailscale-locked firewall rule).
- **Encryption:** HTTPS/TLS 1.3 in transit and encryption at rest on Modal's side. The Modal hop is not application-layer E2EE; payload retention is zero for Servers, but Modal as host can technically access traffic — see Data privacy & retention.

## Findings & troubleshooting log (what we hit)

Concrete issues encountered while building this setup, with the fix:

- **Modal CLI crashes on Windows** with `'charmap' codec can't encode character '\u2713'` → prefix commands with `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`.
- **`ollama pull` failed with `412 ... requires a newer version of Ollama`** using `ollama/ollama:0.30.8` → bumped image tag to `ollama/ollama:0.40.23`.
- **Model list empty, needed manual refresh; viewing WebUI woke the GPU** → `@modal.web_server` was replaced by `@app.server`; Open WebUI's `/api/tags`, `/api/version`, `/api/ps` calls on page load were hitting Modal and triggering cold starts even when returning `503` (observed 47 requests/hour: 11×2xx, 36×5xx, 3 containers started, ~$0.22 spent without prompts). Fixed by adding local `ollama-proxy`: model list/version/ps served locally, only inference forwarded. Model list now always appears; page views are free.
- **First prompt after idle returns `503`** → expected Modal Server zero-to-one behavior (Servers don't queue). The `503` triggers cold start (~30–85s observed); retry once warm. `min_containers=1` avoids it but bills L40S 24/7 (~$1.95/hr).
- **Auth `401 Webhook token not found` even with a valid-looking token** → two causes: (1) using a Modal API Token (`ak-...`/`as-...`) instead of Proxy Token (`wk-...`/`ws-...`), and (2) RBAC/environment scoping — token existed but wasn't allowed to `main` (`modal workspace proxy-tokens list --environment main` was empty). Fix: `modal workspace proxy-tokens allow <wk-id> main`; Bearer value is `wk-<id>.<ws-<secret>` (or `Modal-Key`/`Modal-Secret` headers).
- **Log noise from unused connections** → disabled the default local Ollama connection (`http://host.docker.internal:11434`) and the unused OpenAI connection (empty key caused 401s to `api.openai.com`).
- **Phone can't reach WebUI / Safari white screen** → Windows Firewall had no inbound allow rule for port 3000. Added an inbound rule locked to `-InterfaceAlias "Tailscale"`, TCP 3000, `-RemoteAddress <client-tailscale-ip>` (iPhone only). The firewall rule only admits tailnet peers on the Tailscale interface, not the public internet; other Tailscale users' devices are in separate tailnets and cannot route to your `100.x` IP.
- **Kept getting logged out on iPhone** → Safari Private Browsing wipes cookies when tabs close; Open WebUI session cookie lasts ~4 weeks (`auth.jwt_expiry = 4w`) in a normal tab. Use normal browsing and a normal-tab bookmark/home-screen shortcut.
- **Couldn't "install" Open WebUI as an app** → PWA/service-worker install needs a secure context (HTTPS or localhost); plain `http://100.x.x.x:3000` only supports Safari's Share → Add to Home Screen shortcut. For true PWA/HTTPS, use Tailscale Serve (`tailscale serve --bg http://127.0.0.1:3000`) with MagicDNS + HTTPS enabled; PWA install then works.
- **Cost observed `$0.22` with no prompts** → from UI-triggered cold starts before the proxy. L40S ≈ $0.0325/min; ~$0.20 per cold session (startup + 5 min warm window); viewing UI is $0 after the proxy. $30 credit ≈ ~150 cold sessions.
- **Model switching confusion** → weights live in the Modal Volume and Ollama serves whichever model the request names; `ollama-proxy` only forwards inference + serves the static model list. Adding a model requires `MODELS` in `modal_ollama.py`, `modal run ...::pull` + deploy, an entry in `nginx/tags.json`, and recreating `ollama-proxy`. Switching models can cause VRAM unload/reload delays; 48 GB fits one 35B `q4_K_M` comfortably.
- **Modal data privacy/retention** → Server payloads are not stored (proxied in-flight); Web Functions/Functions inputs/outputs retain up to 7 days (why we migrated); logs 1 day on Starter; DPA/SOC 2/TLS/at-rest/isolation provide contractual and operational protection, but Modal as host can technically access in-flight data (not E2EE). See "Data privacy & retention (Modal)".

## Secrets

Never commit: `WEBUI_SECRET_KEY`, `MODAL_PROXY_TOKEN`, Modal Token ID/Secret, `.env` files, or the Open WebUI API key. Keep `WEBUI_SECRET_KEY`, `MODAL_OLLAMA_URL`, and `MODAL_PROXY_TOKEN` in `.env` (gitignored).
