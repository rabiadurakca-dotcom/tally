# tally - Rabia (Robin) Durak

- VM user / port: student02 / 8102
- Live: http://52.147.206.234:8102
- Last green pipeline run that deployed: https://github.com/rabiadurakca-dotcom/tally/actions/runs/48399797415
- tally-check score: 33/33 (full output below)
- Runbook: [docs/RUNBOOK.md](docs/RUNBOOK.md)

## Reflection

### 1. The path of one vote

Phone browser → internet → VM `52.147.206.234`, TCP port **8102** → Docker port mapping `8102 → 8080` → **nginx** inside the container, listening on **8080**. nginx checks the request: body under 16k (else 413), write rate limit 2 r/s (else 429), and adds the security headers. `location /api/` → `proxy_pass` to `upstream api` = **uvicorn on 127.0.0.1:8000** (same container, loopback only) → the FastAPI app handles `POST /api/polls/{id}/votes` → it writes to the **SQLite file `/data/tally.db`**, which lives in the named volume **`tally-data`** on the VM disk. The answer goes back the same way: uvicorn → nginx → Docker → internet → phone.

### 2. Why only nginx faces the outside

nginx is the single, hardened front door. It does the rate limiting, the body size limit and timeouts (against slowloris), sets security headers on every response, hides its version (`server_tokens off`) and blocks `/api/docs`, `/api/openapi.json` and dotfiles. The API listens on `127.0.0.1:8000`, so nothing outside the container can reach it.

If port 8000 were published, an attacker could talk to uvicorn directly and skip all of that: brute-force the `ADMIN_TOKEN` and spam votes with no rate limit, send huge bodies, hold connections open slowly, and get responses without security headers. One exposed port would undo every nginx protection.

### 3. What happens to the polls on a deploy

The container is replaced (`docker rm -f` + `docker run` with the new image), but the data is not in the image: it lives in the named volume `tally-data`, mounted at `/data`. The new container mounts the same volume, so every poll and vote survives. The container itself is read-only (`--read-only`); only `/data` and `/tmp` are writable.

Proof. Before the deploy:

```
$ docker inspect -f '{{.Config.Image}}' tally
ghcr.io/rabiadurakca-dotcom/tally:5ccf8c6fae26c48b11176235e0ca41c427d6eccd
$ curl -s http://127.0.0.1:8102/api/polls
[{"id":1,"question":"Does my data survive?","closed":false,"created_at":"2026-12-09T06:48:47.805000Z","total_votes":0}]
```

After the pipeline deployed a new commit:

```
$ docker inspect -f '{{.Config.Image}}' tally
ghcr.io/rabiadurakca-dotcom/tally:725aa1b6c94ea4d615f881c678e3814f5c9b21a4
$ curl -s http://127.0.0.1:8102/api/polls
[{"id":1,"question":"Does my data survive?","closed":false,"created_at":"2026-12-09T06:48:47.805000Z","total_votes":0}]
```

New image, same poll.

### 4. Which client IP nginx sees

My access log shows **`172.17.0.1`** for every client, for example:

```
172.17.0.1 - - [09/Dec/2026:20:32:40 +0000] "GET /api/polls HTTP/1.1" 200 119 "-" "curl/7.81.0"
```

`172.17.0.1` is the Docker bridge gateway. When a request comes in on port 8102, Docker's port forwarding (docker-proxy / NAT) opens a new connection to the container, so nginx sees Docker's address, not the phone's real IP.

For the rate limit this means that `limit_req_zone $binary_remote_addr` puts **all users in one bucket**. Everyone shares 2 writes/s and 20 reads/s. One abusive client can get 429s for everybody, and I can't block a single attacker by IP. To fix it, the real IP must reach nginx: a trusted proxy in front that sends `X-Forwarded-For` (plus `set_real_ip_from`), or a port mapping that keeps the source IP.

### 5. Which gate failed, and how I fixed it

The tests and the scans (gitleaks, semgrep, Trivy fs and image) were green from the first run. The **deploy gate** failed several times (runs #2 to #6):

1. `Host key verification failed`: my `known_hosts` line was missing after an edit. The job refused to connect, which is correct with `StrictHostKeyChecking yes`. Fix: restore the pinned `VM_KNOWN_HOSTS` line (`52.147.206.234 ssh-ed25519 ...`) and strip Windows `\r`. I did **not** turn host key checking off.
2. `Load key: error in libcrypto`: the private key was damaged by copy/paste from Windows (line breaks). Fix: store the key as one base64 line in `VM_SSH_KEY` and decode it in the job (`base64 -d`). I checked the key locally with `ssh-keygen -y` first.
3. A missing `\` line continuation broke the SSH config step. Fix: restored it.

Run #7 went green with no gate removed or weakened.

### 6. Rotate ADMIN_TOKEN with little downtime

The token is read from `--env-file` when the container is **created**, so it must be recreated (a few seconds of downtime):

1. `sed -i "s/^ADMIN_TOKEN=.*/ADMIN_TOKEN=$(openssl rand -hex 24)/" ~/tally/.env` and `chmod 600 ~/tally/.env`
2. `IMG=$(docker inspect -f '{{.Config.Image}}' tally)` to keep the same version
3. `docker rm -f tally`, then the same `docker run ... "$IMG"` (full command in docs/RUNBOOK.md)
4. `curl -fs http://127.0.0.1:8102/api/healthz` must succeed. The old token must now get 401 and the new token work.
5. Give the new token only to the admins. If a token ever reached git: rotate first, then clean the history.

## tally-check output

```
tally-check 3.0 ┬╖ user student02 ┬╖ http://127.0.0.1:8102 ┬╖ 2026-12-09 21:30 UTC

1. Front door: nginx
  PASS  F1  your port 8102 answers (HTTP)
  PASS  F3  Server header hides the version (nginx)
  PASS  F4  the tally front end (web/) is served, with correct content types
  PASS  F5  poll pages (/p/<id>) are routed to poll.html
  PASS  F6  /api/ reaches the API, and the API reaches its database
  PASS  F7  the interactive API docs are not public (404/404)

2. Security headers (checked on /, /api/healthz and /app.js)
  PASS  H2  X-Content-Type-Options: nosniff
  PASS  H3  clickjacking blocked (X-Frame-Options or CSP frame-ancestors)
  PASS  H4  Referrer-Policy
  PASS  H5  Content-Security-Policy, no unsafe-inline / unsafe-eval
  PASS  H6  Permissions-Policy

3. Limits and speed
  PASS  L1  a 1 MB request body is refused (413)
  PASS  L2  a normal page load is not rate-limited (200 200 200 200)
  PASS  L3  a flood of 60 votes is rate-limited (54 x 429)
  PASS  L4  text assets are gzip-compressed
  PASS  L5  static assets are cacheable (max-age=3600)

4. The container (your Docker daemon)
  PASS  C1  the container tally is running
  PASS  C2  it has a healthcheck and is healthy
  PASS  C3  one door: only tally publishes a port, and it is 8102
  PASS  C4  it runs as a non-root user (10001:10001)
  PASS  C5  it is locked down (read-only, cap-drop ALL, no-new-privileges)
  PASS  C6  it has a memory limit (256 MB) and a pids limit (100)
  PASS  C7  it restarts by itself (unless-stopped)
  PASS  C8  the data lives on the volume tally-data at /data (/data/tally.db)
  PASS  C9  its logs are rotated (max-size 10m)
  PASS  C10  no secrets baked into the image
  PASS  C11  the image is tagged with a commit SHA (635062b6ec96)

5. Your data (SQLite)
  PASS  B1  the database file passes an integrity check
  PASS  B2  ADMIN_TOKEN is strong (48 characters), and ~/tally/.env is private (600)
  PASS  B3  1 of 1 polls are older than the container's last start (0h 35m ago): the data survives

6. Delivery
  PASS  D1  the live API reports its commit (635062b6ec96)
  PASS  D2  the image carries OCI labels (source + revision = live commit)
  PASS  D3  live = latest main (635062b6ec96): the pipeline shipped it
  info  D4  your images use 111.6MB of the shared disk

Bonus (not in the score: the brief's bonus list, so you know where you stand)
  no    X1  a backup: no ~/backups folder
        how: mkdir -p ~/backups && chmod 700 ~/backups; docker exec tally python -m app.dbtool dump | gzip > ~/backups/tally-$(date +%F-%H%M).sql.gz
  no    X2  nightly backups from your crontab
        how: crontab -e: the dump line above at 02:30 (write % as \%), keep the newest 7

7. Pre-review of your repo and pipeline (not scored: the instructor still reads them)
  reviewing https://github.com/rabiadurakca-dotcom/tally @ main (635062b6ec96)
  PASS  R1  Dockerfile (Dockerfile): pinned base, non-root USER, HEALTHCHECK, nginx inside, no secrets, .dockerignore
  PASS  R2  ci-cd.yml job 'deploy': docker run --name tally with one door, a named volume, --memory 256 MB, locked down, secrets via --env-file, waits until healthy
  PASS  R3  nginx (nginx/nginx.conf): server_tokens off, body + rate limits, no location drops the security headers
  PASS  R4  docs/RUNBOOK.md covers setup, deploy, roll back and token rotation (816 words)
  PASS  R5  no secret in your git history (gitleaks, whole history)
  FAIL  R6  SUBMISSION.md is missing: link to the run that deployed, tally-check output
        fix: fill in every line of the template in PROJECT.md
  PASS  P1  the pipeline runs on pull requests (ci-cd.yml) and on pushes (ci-cd.yml)
  PASS  P2  pytest runs (job 'test')
  PASS  P3  gitleaks scans the whole history (job 'secret-scan', fetch-depth: 0)
  PASS  P4  semgrep fails the job on findings (job 'sast')
  PASS  P5  Trivy fs fails on HIGH/CRITICAL (job 'deps')
  PASS  P6  Trivy scans the image and fails on HIGH/CRITICAL (job 'build')
  PASS  P7  no gate is bypassed (no || true, continue-on-error, --exit-code 0)
  PASS  P8  deploy job 'deploy' runs only for main, after every gate, and the VM only pulls
  PASS  P9  SSH uses a key from secrets and a pinned host key
  PASS  P10  after the deploy, health and the live commit are checked
  PASS  P11  every action is pinned to a full SHA, and permissions: are least-privilege
  PASS  P12  the last pipeline run on main passed (ci-cd.yml)

Score: 33/33  (graded)
Pre-review: 17/18  (not scored: it shows what a reviewer will look for)
Everything passes. Ship it.

TALLY-CHECK-BEGIN v=3.0 user=student02 port=8102 score=33/33 review=17/18 commit=635062b6ec96d464569fc275a136a898498ae92d at=2026-12-09T21:30:34Z
F1=PASS
F3=PASS
F4=PASS
F5=PASS
F6=PASS
F7=PASS
H2=PASS
H3=PASS
H4=PASS
H5=PASS
H6=PASS
L1=PASS
L2=PASS
L3=PASS
L4=PASS
L5=PASS
C1=PASS
C2=PASS
C3=PASS
C4=PASS
C5=PASS
C6=PASS
C7=PASS
C8=PASS
C9=PASS
C10=PASS
C11=PASS
B1=PASS
B2=PASS
B3=PASS
D1=PASS
D2=PASS
D3=PASS
X1=no
X2=no
R1=PASS
R2=PASS
R3=PASS
R4=PASS
R5=PASS
R6=FAIL
P1=PASS
P2=PASS
P3=PASS
P4=PASS
P5=PASS
P6=PASS
P7=PASS
P8=PASS
P9=PASS
P10=PASS
P11=PASS
P12=PASS
TALLY-CHECK-END

```