# AI Career Intelligence and Engineering Outreach Platform

Finds companies and vacancies, researches what they publicly say they need, matches that to your
projects, and drafts pitches and resume edits **for you to review**. Every model call goes through
[AI Gateway](https://github.com/Avinash24R/AI_Gateway). It never sends, applies or posts anything.

```
discover (jobs + companies) ─▶ one branch per company, in parallel
    verify vacancy ▶ research ▶ check quotes ▶ match ▶ priority ▶ contacts + pitch
                                      ▼
                    report + drafts ▶ resume tailoring ▶ you review, edit, approve, export
```

## Run it on your VM (Ubuntu)

Needs Python 3.10+, the gateway, and a [SerpAPI](https://serpapi.com) key.

### 1. Give the gateway a key for this app

If your gateway already runs from its `deploy/` folder:

```bash
cd ~/AI_Gateway/deploy
openssl rand -hex 32            # copy the output: this is the app's gateway key
nano .env                       # add to GATEWAY_API_KEYS, e.g.  GATEWAY_API_KEYS=me:<old>,career:<new>
docker compose -f docker-compose.prod.yml up -d gateway
curl -s http://127.0.0.1:3421/health
```

If it is not running yet:

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git python3-venv unzip
git clone https://github.com/Avinash24R/AI_Gateway.git ~/AI_Gateway
cd ~/AI_Gateway/deploy && cp .env.prod.example .env && nano .env
#   GROQ_API_KEY=...                       from console.groq.com/keys
#   GATEWAY_API_KEYS=career:<openssl rand -hex 32>
#   POSTGRES_PASSWORD=<openssl rand -hex 24>
#   REDIS_PASSWORD=<openssl rand -hex 24>
#   CACHE_KEY_HMAC_SECRET=<openssl rand -hex 32>
#   CACHE_POLICY=tirac
#   SEMANTIC_CACHE_ENABLED=false
#   DOMAIN=localhost                       (required by the file even without HTTPS)
sudo docker compose -f docker-compose.prod.yml up -d gateway postgres redis
curl -s http://127.0.0.1:3421/health
```

If the published image cannot be pulled, build it (`sudo docker build -t ai-gateway:local ..`) and set
`GATEWAY_IMAGE=ai-gateway:local` in `.env`. Compiling Rust can run out of memory on a 1 GB VM.

**Keep `CACHE_POLICY=tirac`.** With `basic`, the gateway ignores `x-cache-mode`, and if semantic caching
is on, one company's answer could be reused for a similar prompt about another.

### 2. Install the app

```bash
# from your computer
scp career_platform.zip ubuntu@<vm-ip>:~
# on the VM
unzip career_platform.zip && cd AI_career_Intelligenc
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env && nano .env   # GATEWAY_API_KEY, SERPAPI_API_KEY
```

Put your resume at `data/sample_resume.docx` (it is git-ignored). Check `data/profile.json`.

### 3. Run

```bash
python -m app.main doctor                                   # gateway and both models answer
python -m app.main run --location "Ahmedabad, India" --max-jobs 2 --max-companies 1   # small first run
python -m app.main list
python -m app.main show    <run_id> <company-id>
python -m app.main edit    <run_id> <company-id> email.txt
python -m app.main approve <run_id> <company-id>
python -m app.main export  <run_id> <company-id>            # copies approved drafts to var/approved/
```

The full report is `var/outputs/<run_id>/report.md`. Editing a file after approval cancels the approval.
Editing `research.json` or `match.json` records your correction but does not redraft the pitch.
If a run stops (budget, crash, closed SSH): `python -m app.main run --run-id <run_id>` continues it.
Use `tmux` for long runs.

### 4. Optional: run every week

```bash
mkdir -p var
nano deploy/career-agent.service      # set User and paths
sudo cp deploy/career-agent.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now career-agent.timer
journalctl -u career-agent -n 50
```

## Limits to plan around

| Limit | What happens | Setting |
|---|---|---|
| Provider tokens per minute (Groq free tier is small) | Calls are paced; a run takes several minutes | `LLM_TOKENS_PER_MINUTE`, `LLM_MIN_INTERVAL_SECONDS` |
| Provider requests/day and tokens/day | Run stops or warns; resume next day | use small `--max-jobs` |
| Gateway `DAILY_TOKEN_BUDGET` (200k by default in prod) | Run stops cleanly and can resume | gateway `.env` |
| Search quota: a default run makes roughly 50 searches | Searches fail once used up | `MAX_SEARCHES_PER_RUN`, your SerpAPI plan |

Check your provider's current limits in its console; they change often.

**Ollama instead of Groq:** set the gateway to `LLM_PROVIDER=ollama`, set both model names in `.env`, and
`LLM_TOKENS_PER_MINUTE=0`. Very small models often fail to return valid JSON, and the gateway gives each
call 60 seconds, so CPU-only inference of long prompts may time out.

## Troubleshooting

| Message | Fix |
|---|---|
| `gateway rejected GATEWAY_API_KEY` | the key after `career:` in the gateway must equal `GATEWAY_API_KEY` |
| `cannot connect to the gateway` | `curl 127.0.0.1:3421/health`, `docker compose ... logs gateway` |
| `gateway cannot serve model` | model names in `.env` do not exist at your provider |
| `HTTP 502 upstream_failure` | gateway logs: bad provider key, or request over the provider's size limit |
| `HTTP 503 overloaded` repeatedly | provider rate limit: raise the interval or lower the token limit |
| `Search failed: quota exceeded` | Check your SerpAPI usage, or set `SEARCHAPI_API_KEY` to a working key from SearchAPI.io. |

## Development

```bash
pip install -r requirements-dev.txt
pytest && ruff check . && bandit -q -r app && pip-audit -r requirements.txt
```

See `docs/AUDIT.md`, `docs/ARCHITECTURE.md` and `examples/` (fictional data).
