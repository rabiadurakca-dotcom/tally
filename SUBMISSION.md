# tally - Rabia (Robin) Durak

- VM user / port: student02 / 8102
- Live: http://52.147.206.234:8102
- Last green pipeline run that deployed: <<RUN LINK>>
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
<<TALLY-CHECK OUTPUT>>
```