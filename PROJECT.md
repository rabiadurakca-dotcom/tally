# PLAT-600 · Ship tally

> **Ticket PLAT-600.** The product team built **tally** (live polls) for next week's all-hands.
> It runs on their laptops. Take it to production on the shared VM: in a container, behind nginx,
> shipped **only** by a pipeline with security gates. **You have one week.**

The full brief (architecture, rules, timeline, a step-by-step guide, grading, FAQ) is the **PDF from your
instructor**. This page is the short version you keep next to your code.

## What you get

| | |
|---|---|
| This repo | Click **Use this template** → create **your own public repo** called `tally`. |
| A VM account | `ssh studentNN@52.147.206.234`, a VM for this project only (same username + password as Sessions 9-13). Your own rootless Docker. |
| One port | `81NN` (student01 = 8101 ... student15 = 8115). Also in `~/.lab.env` as `APP_PORT`. |
| A checker | `tally-check` on the VM: the same script the instructor grades with. It checks your running container and its data (scored), then pre-reviews your repo and pipeline (not scored). Also in your browser: **https://52.147.206.234:8099**, sign in with your VM username + password, with a **Check now** button. |

## What you build

The Session 9/10 pattern: **one container**, with nginx (the front door) and the API inside.

```
                  your port 81NN (HTTP)      container "tally" (one image)
 browser  ─────────────────────────────►  nginx :8080 ── /api/ ──► API 127.0.0.1:8000 ──► /data/tally.db
                                           serves web/                                    (volume tally-data)
 git push ─► GitHub Actions: test · gitleaks · semgrep · trivy · build · scan ─► registry ─► ssh deploy ─► VM
```

You write **three files** (plus `.dockerignore` and two Markdown docs). Nothing else: no scripts, no compose file.

```
Dockerfile  (+ .dockerignore)   1. the image: nginx + web/ + the API; its CMD starts them (no script file)
nginx/nginx.conf                2. the front door
.github/workflows/ci-cd.yml     3. the gates, the build and the deploy job (docker run --name tally, EXACT name)
docs/RUNBOOK.md                 doc: how to set up, deploy, roll back, rotate the token
SUBMISSION.md                   doc, EXACT name: your hand-in (template at the bottom of this file)
```

## The checklists: Docker, Nginx, CI/CD

`tally-check` IDs are in brackets: run it on the VM as often as you like. F/H/L/C/B/D are scored (33);
X = bonus lines; R/P are the pre-review (no points, it shows what the instructor's review will find).

**1. Docker: `Dockerfile` + `.dockerignore`**
- [ ] pinned base (no `latest`), `api/requirements.txt` installed, no pip/compilers/tests in the final image [R1]
- [ ] one image: nginx + your `nginx.conf` + `web/` + the API
- [ ] a `.dockerignore` keeps `.git`, tests, caches and secrets out of the build [R1]
- [ ] a non-root `USER`; `/data` belongs to that user [C4]
- [ ] no secret: no `ENV`/`ARG`/`COPY` of tokens, passwords or keys [C10] [R1]
- [ ] `ARG GIT_SHA` → `ENV GIT_SHA`, so `/api/version` shows the commit [D1]
- [ ] a `HEALTHCHECK` on `http://127.0.0.1:8080/api/healthz` [C2]
- [ ] the `CMD` starts the API on 127.0.0.1:8000, then nginx in the foreground; no script file [F1]

**2. Nginx: `nginx/nginx.conf`**
- [ ] runs as your user on a read-only filesystem: `listen 8080`, pid and temp paths in `/tmp` [F1] [R3]
- [ ] `server_tokens off` [F3]
- [ ] serves `web/` [F4], `/p/<id>` → `poll.html` [F5], `/api/` → `127.0.0.1:8000` [F6]
- [ ] `/api/docs` and `/api/openapi.json` not reachable [F7]
- [ ] on **every** response (pages, `/api/`, static files): nosniff, X-Frame-Options, Referrer-Policy, CSP without `unsafe-inline`, Permissions-Policy [H2-H6] [R3]
- [ ] 1 MB body refused with 413 [L1]; writes rate-limited with 429 [L3] without breaking a normal page load [L2]
- [ ] gzip for text [L4], cache headers on static files [L5]

**3. CI/CD: `.github/workflows/ci-cd.yml` + its secrets and settings**

*A. Once, by hand (brief section 6, "The deploy key")*
- [ ] deploy key on your laptop: `ssh-keygen -t ed25519 -N "" -C tally-deploy -f tally_deploy`
- [ ] `tally_deploy.pub` appended to `~/.ssh/authorized_keys` on the VM (folder 700, file 600); your password never goes to GitHub
- [ ] `ssh-keyscan -t ed25519 <VM IP> > vm_known_hosts`, and `ssh-keygen -lf vm_known_hosts` matches the fingerprint in the brief
- [ ] Settings → Secrets and variables → Actions → **Secrets**: `VM_SSH_KEY` = the whole `tally_deploy` file, `VM_KNOWN_HOSTS` = the whole `vm_known_hosts` file
- [ ] same page → **Variables**: `VM_HOST` = the VM IP, `VM_USER` = `studentNN`
- [ ] delete `tally_deploy` from your repo folder (a committed key fails gitleaks) [R5]
- [ ] `~/tally/.env` on the VM: `ADMIN_TOKEN` (24+ random characters), `chmod 600`; it stays on the VM [B2]
- [ ] no registry secret needed: the built-in `GITHUB_TOKEN` pushes to GHCR and lets the VM pull

*B. Triggers and safety*
- [ ] `on:` push to `main` + every `pull_request` [P1]; top-level `permissions: contents: read`, `packages: write` only where you push [P11]
- [ ] every `uses:` pinned to a 40-character SHA with `# vX.Y.Z` [P11]; secrets only via `${{ secrets.NAME }}` in `env:`, never echoed

*C. Gates, on every PR and push*
- [ ] `pytest`, gitleaks on the full history (`fetch-depth: 0`), semgrep, Trivy fs [P1-P5]
- [ ] a failing gate stops the pipeline: no `|| true`, no `continue-on-error`, no `--exit-code 0` on a gate [P7]
- [ ] third-party actions pinned to a full commit SHA; `permissions:` least privilege [P11]

*D. Build and scan, after the gates*
- [ ] `--build-arg GIT_SHA=<commit>`, tagged with the commit SHA [C11], labelled `org.opencontainers.image.source` + `.revision` [D2]
- [ ] Trivy image scan: fixable HIGH/CRITICAL fail the run [P6]
- [ ] on `main` only: push **the image that was scanned** to GHCR [P8]

*E. Deploy job, pushes to `main` only*
- [ ] SSH with a **key** (not your password) and a **pinned host key** (no `StrictHostKeyChecking=no`, no `accept-new`, no `ssh-keyscan`) [P9]
- [ ] pulls the tag it pushed; never rebuilds on the VM [P8]
- [ ] `docker run --name tally` [C1], only `-p 81NN:8080` [C3], `-v tally-data:/data` [C8], `--env-file ~/tally/.env`, never `-e` [R2]
- [ ] locked down: `--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true` [C5]
- [ ] `--memory` (≤ 512 MB) + `--pids-limit` [C6], `--restart unless-stopped` [C7], `--log-opt max-size` [C9]
- [ ] proof: waits for healthy [C2], then health 200 **and** live `/api/version` commit = the deployed commit, or the job fails [P10]
- [ ] prunes old images: the disk is shared [D4]

*F. Done when*
- [ ] what runs on the VM is the latest `main` [D3], and the last run on main is green [P12]
- [ ] the database file is healthy [B1]; polls survive a restart, a deploy and a VM reboot [B3]

**Plus two Markdown docs**
- [ ] `docs/RUNBOOK.md`: first-time VM setup, how a deploy works, roll back, rotate `ADMIN_TOKEN` [R4]
- [ ] no secret anywhere in your git history [R5]; `SUBMISSION.md` filled in [R6]
- [ ] bonus: a real dump in `~/backups` (folder `chmod 700`), under 7 days old, one restore tried [X1]; nightly from cron [X2]

## Cheat sheet: the container + its data

Copy-paste versions of the brief's sections 7 and 8. Plain `docker`, one container.

```bash
docker ps                                   # name, health, port
docker logs -f tally                        # nginx and the API, in one log
docker restart tally                        # the data stays in the volume tally-data
docker inspect -f '{{.State.Health.Status}}' tally      # healthy / starting / unhealthy
docker exec -it tally sh                    # a shell inside (read-only, as uid 10001)
# never: docker volume rm tally-data, docker system prune --volumes (that IS your database)

# bonus: back up (tally-check X1 looks in ~/backups)
mkdir -p ~/backups && chmod 700 ~/backups
docker exec tally python -m app.dbtool dump | gzip > ~/backups/tally-$(date +%F-%H%M).sql.gz

# restore one (replaces all polls and votes)
gunzip -c ~/backups/<file>.sql.gz | docker exec -i tally python -m app.dbtool restore

# tally-check (or Check now at https://52.147.206.234:8099, signed in as you: same script, same score)
echo https://github.com/<you>/tally > ~/.tally-repo   # once, Day 1: which repo is yours
tally-check                                           # everything
tally-check --review-only                             # only the repo + pipeline pre-review
tally-check --branch my-branch                        # pre-review a branch before you merge it
```

## Rules of the shared VM (short version)

1. **Your account, your port.** Publish nothing but `81NN`. Never touch another student's account, files, containers or app.
2. **Budget:** your container's memory limit is **512 MB at most**. Images under 3 GB.
3. **Build in CI, not on the VM.** It has 4 vCPUs for everyone. Deploys pull ready-made images.
4. **Secrets:** `.env` stays `chmod 600`. A secret that reaches git is burned: rotate it, then clean up.
5. **No scanning, flooding or load-testing** of anything but your own port (`tally-check` included).

## Hand-in: `SUBMISSION.md`

```markdown
# tally - <your name>
- VM user / port: studentNN / 81NN
- Live: http://52.147.206.234:81NN
- Last green pipeline run that deployed: <link>
- tally-check score: NN/33 (paste the full output below)

## Reflection (150 words max each)
1. Draw the path of one vote from a phone to the database file. Name every hop and port.
2. Why does only nginx face the outside, with the API on 127.0.0.1:8000 inside the container?
   What would an attacker gain if port 8000 was published?
3. What happens to the polls when your pipeline deploys a new version? Prove it (commands + output).
4. Look at your nginx access log after a day online. Which client IP do you see, and why?
   What does that mean for your rate limit?
5. Which gate failed during your week? What did it find, and how did you fix it (not bypass it)?
6. Rotate ADMIN_TOKEN with as little downtime as possible: list the exact steps.

## tally-check output
<paste>
```
