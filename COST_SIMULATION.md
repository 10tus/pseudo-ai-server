# Cost Simulation

Detailed cost model and simulations for the self-hosted AI stack: Open WebUI + local `ollama-proxy` on the PC, Ollama on a Modal L40S Server.

> All numbers are estimates based on observed behavior and Modal's published L40S rate. Actual bills vary with request length, output tokens, Modal billing granularity, model-switch reloads, and startup time.

## Assumptions

| Parameter | Value | Notes |
|---|---:|---|
| L40S rate | **$1.95/hour** = **$0.0325/min** | Modal serverless GPU rate used in this repo |
| Cold-start startup | **~90 seconds (1.5 min)** | Observed Modal Server startup: 84.6s, 96.5s, 97.8s, 98.1s |
| Scaledown window | **300 seconds (5 min)** | `SCALEDOWN_S = 300` in `modal_ollama.py`; container stays warm 5 min after the last request |
| Max containers | **1** | `max_containers=1`; one GPU, no parallel containers |
| Serving concurrency | **1 slot** | `OLLAMA_NUM_PARALLEL=1`; concurrent prompts share the container but Ollama serializes generation |
| Model preload | Primary model warmed during startup | Switching to another pulled model can add VRAM unload/reload time (not modeled below) |
| UI traffic | **$0** | `/api/tags`, `/api/version`, `/api/ps` are served locally by `ollama-proxy`; viewing/refreshing WebUI does not wake Modal |
| Model switching | Not included | Different model request may unload/reload weights in 48 GB VRAM |

### Billing model

A **session** is one continuous warm container lifetime:

- Starts with a cold start (~90s startup + model preload) triggered by the first inference request after scale-to-zero.
- The first request after idle gets `503` immediately, triggers the container, and must be retried once ready.
- Stays warm while requests arrive within 5 min of each other; the scaledown timer resets on each request.
- Ends 5 min after the last request, then scales to zero.

**Cost per session:**

```
GPU minutes = startup(1.5) + active span(first→last request) + scaledown(5)
Cost        = GPU minutes × $0.0325
```

- Isolated single prompt: `1.5 + 0 + 5 = 6.5 min` → **$0.211**
- Continuous 1-hour busy session: `1.5 + 60 + 5 = 66.5 min` → **$2.161**
- Fixed overhead per cold session: **6.5 GPU-min = $0.211** (startup + scaledown)

**Session merging rule:** prompts across all users share the same container. If the gap between consecutive prompts (any user) is **≤ 5 min**, they are in the same warm session; if **> 5 min**, the next prompt starts a new cold session.

### Concurrent prompts

With 3 users prompting at the same moment:

- While scaled to zero, all simultaneous prompts receive `503` and trigger **one** cold start (one container, `max_containers=1`). There is no dual cold start.
- Once warm, all prompts share the same GPU session. With `OLLAMA_NUM_PARALLEL=1`, generation is serialized (the second waits), but there is no extra startup or container charge.
- The session stays warm until 5 min after the *last* request in the group.
- The original `503` requests are not queued — each user retries once the container is ready.

## "Many prompts in one hour"

Yes — once the container is warm, cost is dominated by **wall-clock GPU time**, not prompt count. A continuous busy hour costs about **$2.13–$2.16** whether it serves ~13 prompts or 60+ prompts, as long as gaps stay within the 5-minute warm window.

### Comparison: 60 prompts in different patterns

| Scenario | Prompts | Sessions | GPU min | Cost | Per prompt |
|---|---:|---:|---:|---:|---:|
| 60 prompts all in a 1-min burst | 60 | 1 | 7.5 | **$0.24** | $0.004 |
| 45 prompts: 3 users simultaneous every 4 min for 1h | 45 | 1 | 62.5 | **$2.03** | $0.045 |
| 60 prompts, 1/min for 60 min (one warm session) | 60 | 1 | 65.5 | **$2.13** | $0.036 |
| 18 prompts: 3 users simultaneous every 10 min for 1h | 18 | 6 | 39.0 | **$1.27** | $0.070 |
| 10 prompts evenly spread over 60 min (6.7 min apart) | 10 | 10 | 65.0 | **$2.11** | $0.211 |
| 60 prompts isolated over the day (>5 min apart) | 60 | 60 | 390.0 | **$12.68** | $0.211 |

Key takeaways:

- **Same 60 prompts:** clustered in 1 min = **$0.24**, spread over a warm hour = **$2.13**, isolated over the day = **$12.68**.
- **Sustained warm hour ≈ $2.16/hour** regardless of prompt count (given gaps ≤ 5 min).
- **Per-prompt cost drops with volume:** ~$0.211 at 1 isolated prompt → ~$0.036 at 60 prompts/hour → ~$0.004 for a tight 60-prompt burst.
- **Simultaneous users share one charge:** 3 users prompting together cost one session (~$0.21), not 3 cold starts; per-prompt drops to ~$0.070.

### Cost per prompt in a contiguous 1-hour session

```
Prompts in 1 warm hour      Cost for that hour     Cost per prompt
~13 prompts (every 5 min)   $2.16                  $0.166  ██████████████████
~16 prompts (every 4 min)   $2.16                  $0.135  ██████████████
~31 prompts (every 2 min)   $2.16                  $0.070  ███████
~61 prompts (every 1 min)   $2.16                  $0.035  ████
```

### Gap just over 5 minutes costs more

Prompts less than 5 min apart keep the container warm; just past 5 min each becomes an isolated cold session and pays startup + scaledown again.

```
Prompt gap over 1h     Prompts/hour   Sessions   Cost/hour   Cost/prompt
1 min                    61              1         $2.16       $0.035
2 min                    31              1         $2.16       $0.070
4 min                    16              1         $2.16       $0.135
5 min (borderline)       13              1         $2.16       $0.166
6 min                    11             11         $2.32       $0.211
10 min                    7              7         $1.48       $0.211
15 min                    5              5         $1.06       $0.211
```

- At a 6-min gap, an hour of sporadic use actually costs **more** than staying continuously warm ($2.32 vs $2.16) while serving fewer prompts.
- Beyond 5 min, longer gaps do not reduce cost per prompt; only fewer prompts or grouping does.

## Three users with different intervals: simulated day

Assume a 24-hour day with:

- **User A (chatty):** 2 sessions/day, 8 prompts every 2 min (14-min span) → `1.5 + 14 + 5 = 20.5 min` = **$0.666** each → **$1.33/day**
- **User B (moderate):** 6 prompts/day, 10 min apart (each gap >5 min → isolated) → `6 × 6.5 min` = **$1.27/day**
- **User C (light):** 5 prompts/day, hours apart (isolated) → `5 × 6.5 min` = **$1.06/day**

| Time | User / activity | Session cost | Cumulative |
|---|---|---:|---:|
| 08:30 | C — 1 isolated prompt | $0.21 | $0.21 |
| 09:00 | A — 14-min session | $0.67 | $0.88 |
| 10:00–10:50 | B — 6 isolated prompts (10 min apart) | $1.27 | $2.15 |
| 12:00 | C — 1 isolated prompt | $0.21 | $2.36 |
| 14:30 | C — 1 isolated prompt | $0.21 | $2.57 |
| 15:00 | A — 14-min session | $0.67 | $3.24 |
| 18:00 | C — 1 isolated prompt | $0.21 | $3.45 |
| 21:30 | C — 1 isolated prompt | $0.21 | **$3.66** |

Totals: 13 sessions, 112.5 GPU-min, **$3.66/day** (~$109.69/30 days).

## Daily usage profiles

```
$0                    $2                    $4                    $6
Light    $1.02/day  ██████                                      1 session/user/day (5 prompts over 4 min)  credit ~29 days
Moderate $2.05/day  ██████████                                  2 sessions/user/day (5 prompts over 4 min) credit ~15 days
Mixed    $3.66/day  ██████████████████                          A chatty, B 10-min interval, C hourly      credit ~8 days
Heavy    $6.00/day  ██████████████████████████████             3 users × 3 sessions/day, 14-min spans     credit ~5 days
```

| Profile | GPU min/day | Cost/day | 30-day cost | $30 credit lasts |
|---|---:|---:|---:|---:|
| Light (3 × 1 session/day, 4-min chat) | 31.5 | $1.02 | $30.71 | ~29 days |
| Moderate (3 × 2 sessions/day, 4-min chat) | 63.0 | $2.05 | $61.42 | ~15 days |
| Mixed (above simulation) | 112.5 | $3.66 | $109.69 | ~8 days |
| Heavy (3 × 3 sessions/day, 14-min spans) | 184.5 | $6.00 | $179.91 | ~5 days |
| One continuous busy hour/day | 66.5 | $2.16 | $64.84 | ~14 days |
| Continuous 24/7 L40S | 1440 | $46.80 | $1,404.00 | <1 day |

## Credit budget

- **$30/month credit** = **$1.00/day average** = **~923 GPU-min/month** = **~30.8 GPU-min/day**
- **Isolated cold session:** 6.5 GPU-min → **~$0.211** each; credit covers **~142 isolated sessions/month (~4.7/day)**
- **Busy 1-hour session:** 66.5 GPU-min → **$2.161** each; credit covers **~13.9 one-hour sessions/month**
- **Light daily use** (3 sessions/day of 4 min): ~31.5 GPU-min/day → just about uses the entire $30/month credit (~$30.71/30d)

### 30-day cumulative spend (ASCII)

```
Profile   Day 5     Day 10    Day 15    Day 20    Day 25    Day 30
Light     $5.12     $10.24    $15.36    $20.48    $25.59    $30.71
Moderate  $10.24    $20.48    $30.71    $40.95    $51.19    $61.42
Mixed     $18.28    $36.56    $54.84    $73.13    $91.41    $109.69
Heavy     $30.00    $60.00    $90.00    $120.00   $150.00   $180.00
```

For reference, the `$0.22` observed in testing was consistent with one cold session (startup + 5 min warm window + test prompts).

## How to keep costs low

1. **Batch prompts into conversations.** Multiple prompts within 5 min share one warm session; isolated prompts >5 min apart each cost the full $0.21 overhead.
2. **Don't let gaps land just above 5 min.** 6-min spacing during an active hour costs more ($2.32) than continuous warm operation ($2.16).
3. **Have users overlap their sessions.** With `max_containers=1`, concurrent users share one container/session; simultaneous prompts pay one startup/scaledown, not one per user.
4. **Avoid reloading during the warm window unnecessarily.** Model loads persist in VRAM; switching models can trigger unload/reload delays.
5. **Lower `SCALEDOWN_S`** (e.g. 60–120s) if usage is sporadic — it reduces idle-warm time after the last prompt but increases cold starts for gaps >1–2 min. Currently 300s.
6. **Use the local proxy (already installed).** It keeps UI browsing free; only inference triggers Modal.
7. **Watch spend** in Modal Dashboard → Usage/Billing and adjust behavior before the $30 credit runs out.

## Reproducible calculation

```python
RATE = 1.95 / 60       # $/min (L40S)
UP = 1.5               # min cold-start startup
DOWN = 5.0             # min scaledown window

def sessions(times_min):
    times = sorted(times_min)
    groups, first, last = [], times[0], times[0]
    for t in times[1:]:
        if (t - last) * 60 <= 300:   # gap <= 5 min stays warm
            last = t
        else:
            groups.append((first, last))
            first = last = t
    groups.append((first, last))
    return groups

def cost(times_min):
    return sum(RATE * (UP + (b - a) + DOWN) for a, b in sessions(times_min))

# Example: 60 prompts, one per minute
print(cost(range(60)))   # ~2.1288
```

## Caveats

- Startup time varies (~30–98s observed depending on conditions); at 30s startup an isolated session is ~5.5 min ≈ $0.179 instead of $0.211.
- Prompt processing/output tokens add to the active span; long generations can extend a session and the scaledown timer.
- Different models may add VRAM unload/reload time and load delays not modeled here.
- Real bills use Modal's actual metering; treat these figures as planning estimates.
- The local `ollama-proxy` and Tailscale only affect *whether* Modal is called, not the L40S hourly rate.
