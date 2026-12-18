# Step-by-Step Setup

Run these in order. Commands in code blocks are run on the machine noted in the heading.

## Phase 0 — Prepare your PC

```bash
# Install Docker Desktop (includes docker compose)
# Install Tailscale: https://tailscale.com/download

# Install Modal CLI
pip install modal
```

---

## Phase 1 — Tailscale private mesh

### 1.1 Install Tailscale on your PC
1. Download Tailscale from https://tailscale.com/download and install.
2. Sign in (Google/GitHub/Microsoft account).
3. Bring the tunnel up and get your PC's Tailscale IP:
   ```bash
   tailscale up
   tailscale ip -4
   ```
   Note the `100.x.x.x` address.

### 1.2 Install Tailscale on your phone (and laptop)
1. Install the Tailscale app from the App Store / Play Store (or desktop app).
2. Sign in with the **same account**.
3. Turn on the Tailscale VPN toggle.

### 1.3 Security hardening (quick)
- Do **not** port-forward anything on your router. Tailscale handles NAT traversal via outbound connections—no inbound ports.
- Keep `WEBUI_SECRET_KEY` in `.env`, never commit it.
- Optionally enable Tailscale ACLs to restrict which devices can reach `:3000`. By default all devices in your tailnet can reach each other.
- When your PC is off, everything stops. No stale public endpoint.

---

## Phase 2 — Open WebUI in Docker on your PC

### 2.1 Create the compose file and proxy config
Copy `docker-compose.yml` and the `nginx/` folder from this repo into `~/open-webui/`:

```yaml
services:
  open-webui:
    image: ghcr.io/open-webui/open-webui:main
    container_name: open-webui
    ports:
      - "0.0.0.0:3000:8080"
    volumes:
      - ./data:/app/backend/data
    environment:
      - WEBUI_SECRET_KEY=${WEBUI_SECRET_KEY}
    depends_on:
      - ollama-proxy
    restart: unless-stopped

  ollama-proxy:
    image: nginx:alpine
    container_name: ollama-proxy
    environment:
      - MODAL_OLLAMA_URL=${MODAL_OLLAMA_URL}
      - MODAL_PROXY_TOKEN=${MODAL_PROXY_TOKEN}
    volumes:
      - ./nginx/ollama-proxy.conf.template:/etc/nginx/templates/default.conf.template:ro
    restart: unless-stopped
```

Also copy `nginx/ollama-proxy.conf.template` to `~/open-webui/nginx/ollama-proxy.conf.template`.

Note: `0.0.0.0:3000` makes Open WebUI listen on all interfaces so Tailscale can reach it. Your router's firewall still blocks it from the public internet—only Tailscale devices can reach the `100.x.x.x` IP (lock the Windows firewall rule to the Tailscale interface and allowed device IPs). The `ollama-proxy` service publishes no host ports; it is only reachable from Open WebUI inside the Compose network.

### 2.2 Create `.env`
```bash
echo "WEBUI_SECRET_KEY=$(openssl rand -hex 32)" > ~/open-webui/.env
```
`MODAL_OLLAMA_URL` and `MODAL_PROXY_TOKEN` are added in Phase 4.

### 2.3 Start it
```bash
cd ~/open-webui && docker compose up -d
```

### 2.4 Test from your phone
On your phone (Tailscale ON), open:

```
http://100.x.x.x:3000
```

Replace with your PC's Tailscale IP. You should see Open WebUI. Create an account.

---

## Phase 3 — Modal (serverless GPU)

### 3.1 Authenticate
```bash
modal setup
```

### 3.2 Download the model into the Volume (no GPU cost)
```bash
modal run modal_ollama.py::pull
```

### 3.3 Deploy the Server
```bash
modal deploy modal_ollama.py
```
Note the printed URL — it is a Modal **Server**, so the URL may differ from the old Web Function URL (e.g. it includes the server/class name rather than `serve`).
Auth is required by default. On Windows, prefix Modal CLI commands with `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`.

Server behavior: after 5 min idle it scales to zero; the first request then returns `503` immediately and triggers cold start (~30–120s). Retry once the container is ready — see README "Tradeoffs".

### 3.4 Adding another model (optional)
1. Add the model tag to `MODELS` in `modal_ollama.py` (first entry is preloaded at startup; others load on first request).
2. Pull into the Volume and deploy:
   ```bash
   modal run modal_ollama.py::pull
   modal deploy modal_ollama.py
   ```
3. Add a matching entry to `nginx/tags.json` so the proxy advertises it in `/api/tags` (Open WebUI only shows models listed there).
4. Recreate the proxy: `docker compose up -d --force-recreate ollama-proxy`; refresh Open WebUI.
   - No changes to the Open WebUI connection or `.env` are needed.
   - L40S has 48 GB VRAM — one 35B `q4_K_M` fits; adding large models may cause unload/reload or load failures. Smaller models or one active model at a time are safer.
   - For non-Ollama providers, add a separate connection in Open WebUI instead.

---

## Phase 4 — Connect Open WebUI to Modal

### 4.1 Create a Modal Proxy Token
Modal dashboard → **Settings > Proxy Tokens** (older docs call these API Tokens) → create token. Save **Token ID** (`wk-...`) and **Token Secret** (`ws-...`). Do not use Modal API Tokens (`ak-...`/`as-...`) for proxy auth.

If RBAC/environment scoping is enabled, allow the token to access the deployed environment and verify:
```bash
PYTHONUTF8=1 PYTHONIOENCODING=utf-8 modal workspace proxy-tokens allow <wk-token-id> main
PYTHONUTF8=1 PYTHONIOENCODING=utf-8 modal workspace proxy-tokens list --environment main
```
If the token is not listed for `main`, requests return `401 Webhook token not found` even though the token exists.

### 4.2 Configure the local proxy and Open WebUI
1. Add the Modal Server URL and combined Proxy Token to `~/open-webui/.env`:
   ```bash
   MODAL_OLLAMA_URL=https://<workspace>--my-ai-ollama-ollamaserver.<region>.modal.direct
   MODAL_PROXY_TOKEN=wk-<token-id>.<ws-<token-secret>>
   ```
   The token is `wk-<id>.<ws-<secret>` (Token ID + dot + Token Secret), same Bearer value as before. `ollama-proxy` injects it as `Authorization: Bearer ...` for inference calls; Open WebUI never holds the token.
2. Recreate the proxy with the new environment:
   ```bash
   cd ~/open-webui && docker compose up -d --force-recreate ollama-proxy
   ```
3. Open `http://100.x.x.x:3000` → **Admin Panel > Settings > Connections**.
4. Set the **Ollama API** connection URL to `http://ollama-proxy:11434` with **no API key**.
   - Remove/disable any direct Modal connection and the default local connection (`http://host.docker.internal:11434`).
   - Optionally disable the unused OpenAI connection (empty API key causes harmless 401 log noise).
5. Save. (On existing installs where the connection pointed directly at Modal, replace it with the local proxy URL.)

The proxy serves `/api/tags` (from `nginx/tags.json`), `/api/version`, and `/api/ps` locally and forwards only `/api/chat`, `/api/generate`, `/api/embed`, `/api/embeddings`, and `/api/show` to Modal. To list another pulled model in Open WebUI, add it to `nginx/tags.json` and recreate `ollama-proxy` (see step 3.4).

### 4.3 Test
Select the model (`qwen4:35b-a3b`) and send a message.
- Model list is served locally by the proxy, so it appears even while Modal is scaled to zero — viewing/reloading WebUI no longer starts the GPU.
- First inference request after 5 min idle: `503` immediately, then cold start (~30–120s, observed ~30–85s) — retry once ready.
- Subsequent: fast while warm.
- 5 min idle → scales to zero → $0.
- Cost: ~$0.20 per inference cold session (~$0.0325/min L40S); $30 credit ≈ ~150 sessions. UI views are free. See README "Cost expectations" and `COST_SIMULATION.md` for detailed simulations (busy hour, 3-user intervals, concurrency).
- Payloads are not stored on Modal for Servers; see README "Data privacy & retention".

---

## Verify against the checklist
- [ ] Tailscale installed and signed in on PC
- [ ] Tailscale installed and VPN ON on phone/laptop
- [ ] PC Tailscale IP noted (`100.x.x.x`)
- [ ] `~/open-webui/.env` contains `WEBUI_SECRET_KEY`
- [ ] Open WebUI running in Docker on `0.0.0.0:3000`
- [ ] Open WebUI reachable from phone at `http://100.x.x.x:3000`
- [ ] Model pulled into Modal Volume
- [ ] Modal Server deployed (note new URL)
- [ ] Proxy Token created and allowed to `main` (`proxy-tokens list --environment main` shows it)
- [ ] `.env` has `MODAL_OLLAMA_URL` and `MODAL_PROXY_TOKEN`; `ollama-proxy` container running
- [ ] Open WebUI Ollama connection points to `http://ollama-proxy:11434` with no key; other connections disabled
- [ ] Model list shows `qwen4:35b-a3b` without waking Modal on UI view/reload
- [ ] First inference prompt after idle retried after 503/cold start, then succeeds
- [ ] Cost expectations (~$0.20/cold session) and Modal privacy/retention tradeoffs reviewed in README
- [ ] No router port forwarding; `WEBUI_SECRET_KEY` not committed
