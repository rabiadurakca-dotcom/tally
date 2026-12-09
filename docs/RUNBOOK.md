# tally RUNBOOK

## 1. What runs where

- **Code:** stored in the GitHub repo github.com/rabiadurakca-dotcom/tally
- **Image:** built and scanned by GitHub Actions (`.github/workflows/ci-cd.yml`), pushed to GHCR as `ghcr.io/rabiadurakca-dotcom/tally:<commit SHA>`
- **Runs on:** the shared VM `52.147.206.234`, user `student02`, one container named `tally`, published on port `8102`
- **Inside the container:** nginx listens on `8080` (the only port published, as 8102); the API (uvicorn) listens on `127.0.0.1:8000` and is reachable only through nginx
- **Data:** SQLite file `/data/tally.db` in the named volume `tally-data` (survives restarts and redeploys)
- **Secrets:** `ADMIN_TOKEN` lives only in `~/tally/.env` on the VM (chmod 600). The deploy key and host key live only in GitHub Secrets.

## 2. First-time setup

On the VM (as `student02`):

```bash
echo https://github.com/rabiadurakca-dotcom/tally > ~/.tally-repo
mkdir -p ~/tally
echo "ADMIN_TOKEN=$(openssl rand -hex 24)" > ~/tally/.env
chmod 600 ~/tally/.env
```

Deploy key (on the laptop, once):

```powershell
ssh-keygen -t ed25519 -N '""' -C tally-deploy -f tally_deploy
# add tally_deploy.pub to ~/.ssh/authorized_keys on the VM (folder 700, file 600)
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\tally_deploy")) | Set-Clipboard
```

GitHub → Settings → Secrets and variables → Actions:

- Secret `VM_SSH_KEY` = the private key, base64 encoded (one line; the pipeline decodes it with `base64 -d`)
- Secret `VM_KNOWN_HOSTS` = `52.147.206.234 ssh-ed25519 AAAA...` (the VM's pinned host key)
- Variable `VM_HOST` = `52.147.206.234`
- Variable `VM_USER` = `student02`

Then delete the private key from the laptop (`Remove-Item $HOME\tally_deploy`). After the first push, make the GHCR package **public** (Profile → Packages → tally → Package settings → Change visibility) so the VM can pull it.

## 3. Deploy

Normal deploy = push to `main`. Nobody logs in to the VM.

```powershell
git add .
git commit -m "your change"
git push
```

The pipeline runs: `test` → `secret-scan` (gitleaks) → `sast` (semgrep) → `deps` (Trivy fs) → `build` (Trivy image, push to GHCR, main only) → `deploy` (main only).

The deploy job SSHes to the VM (pinned host key, `StrictHostKeyChecking yes`) and runs:

```bash
docker pull "$IMAGE:$TAG"
docker rm -f tally
docker run -d --name tally -p "$APP_PORT:8080" -v tally-data:/data --env-file ~/tally/.env \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 256m --pids-limit 100 --restart unless-stopped \
  --log-opt max-size=10m --log-opt max-file=3 "$IMAGE:$TAG"
```

Post-deploy proof (the job fails if either fails):

```bash
curl -fs http://127.0.0.1:8102/api/healthz
curl -fs http://127.0.0.1:8102/api/version   # must show the new commit SHA
```

Check by hand on the VM:

```bash
docker ps                                          # tally, healthy, 0.0.0.0:8102->8080
docker inspect -f '{{.State.Health.Status}}' tally
docker logs --tail 50 tally
tally-check
```

## 4. Roll back

**Option A (preferred): revert in git.** The pipeline scans and deploys the old code again.

```powershell
git revert HEAD
git push
```

**Option B (fast, by hand on the VM): run the previous image tag.** Every image stays in GHCR, tagged with its commit SHA (see the repo's Packages page or `git log --oneline`).

```bash
source ~/.lab.env
OLD=<previous commit SHA>
docker pull ghcr.io/rabiadurakca-dotcom/tally:$OLD
docker rm -f tally
docker run -d --name tally -p "$APP_PORT:8080" -v tally-data:/data --env-file ~/tally/.env \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 256m --pids-limit 100 --restart unless-stopped \
  --log-opt max-size=10m --log-opt max-file=3 ghcr.io/rabiadurakca-dotcom/tally:$OLD
curl -fs http://127.0.0.1:$APP_PORT/api/version     # shows the old SHA
```

The data is safe in both options: it lives in the `tally-data` volume, not in the image. Never run `docker volume rm tally-data` or `docker system prune --volumes`.

## 5. Rotate ADMIN_TOKEN

The token is read when the container is **created**, so `docker restart` is not enough: the container must be recreated. Downtime is a few seconds.

```bash
# 1. new token, file stays 600
sed -i "s/^ADMIN_TOKEN=.*/ADMIN_TOKEN=$(openssl rand -hex 24)/" ~/tally/.env
chmod 600 ~/tally/.env

# 2. recreate the container with the SAME image that runs now
source ~/.lab.env
IMG=$(docker inspect -f '{{.Config.Image}}' tally)
docker rm -f tally
docker run -d --name tally -p "$APP_PORT:8080" -v tally-data:/data --env-file ~/tally/.env \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 256m --pids-limit 100 --restart unless-stopped \
  --log-opt max-size=10m --log-opt max-file=3 "$IMG"

# 3. prove it
curl -fs http://127.0.0.1:$APP_PORT/api/healthz
```

Then test an admin action with the new token (the old one must now get 401), and give the new token only to the admins. If a token ever reaches git, it is burned: rotate it first, then clean the history.