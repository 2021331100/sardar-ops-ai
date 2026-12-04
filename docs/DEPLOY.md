# DEPLOY.md — VPS deployment (মালিক: Milon)

> VPS-এর সব কাজ Milon-এর। অন্য কেউ server-এ কিছু বদলাতে চাইলে Milon-কে বলবে।
> **এই VPS-এ আরও ~২৫টা production app চলে।** আমাদের কাজ শুধু নিচের "আমাদের জিনিস" তালিকার মধ্যে থাকবে।

## ঠিকানা
| কী | মান |
|---|---|
| URL (HTTPS) | https://mucse.acllubricants.com |
| IP:port | http://82.112.237.249:8220 |
| SSH | `ssh root@82.112.237.249` (key দিয়ে; key Milon-এর কাছে) |
| DNS | Hostinger → `acllubricants.com` → A record `mucse` → `82.112.237.249` |
| SSL | Let's Encrypt (certbot `--nginx`), auto-renew; মেয়াদ 2027-03-04 |
| Login | নিজস্ব sign-in page `/login` (email `demo@mucse.acllubricants.com`; password Milon-এর কাছে, repo-তে নয়)। Logout: `/logout`। খোলা: `/healthz`, `/login`, `/_auth/*`, `/logo.svg` |
| Presenter link | `/login#email=…&password=…` খুললে form আগে থেকে ভরা থাকে (fragment server-এ যায় না)। লিংকটা Milon-এর কাছে, repo-তে নয় |

## আমাদের জিনিস (শুধু এগুলোই ধরবে)
| জিনিস | Path / নাম | Repo-তে copy |
|---|---|---|
| App code | `/srv/sardar-ops-ai/app` (চলমান commit: `DEPLOYED_COMMIT` ফাইলে) | — |
| DB + memory | `/srv/sardar-ops-ai/app/data/sardar.db` (SQLite WAL: incident, history, budget, learn/corrections) | — |
| Secrets | `/srv/sardar-ops-ai/app/.env` (`ANTHROPIC_API_KEY`; git-এ কখনো নয়) | `.env.example` |
| API ×2 (R17) | `sardar-api@8001`, `sardar-api@8002` → 127.0.0.1 | `deploy/vps/sardar-api@.service` |
| Worker | `sardar-worker` | `deploy/vps/sardar-worker.service` |
| nginx (IP:8220) | `/etc/nginx/sites-available/sardar-ops-ai` (upstream `sardar_api`) | `deploy/vps/nginx-sardar-ops-ai.conf` |
| nginx (domain) | `/etc/nginx/sites-available/sardar-ops-ai-domain` | `deploy/vps/nginx-sardar-ops-ai-domain.conf` |
| Firewall | `ufw allow 8220/tcp` (comment `sardar-ops-ai`) | — |
| Sign-in page + logo | `/srv/sardar-ops-ai/app/deploy/vps/auth/` | `deploy/vps/auth/login.html`, `logo.svg` |
| Demo pre-fill | `/srv/sardar-ops-ai/demo.js` (`window.SARDAR_DEMO = {email, password}`; login page-এর field ভরে দেয়; শুধু server-এ, git-এ নয়। মুছে দিলে form খালি) | — |
| Session map | `/etc/nginx/sardar-ops-ai-auth.conf` (`$cookie_sardar_session` → `$sardar_authed`; ভ্যালিড token শুধু এখানে) | `deploy/vps/nginx-sardar-ops-ai-auth.conf.example` |

Media বা upload storage নেই; সব persistent state ওই একটা SQLite ফাইলে।

## নিয়ম (অন্য app-গুলোর নিরাপত্তার জন্য)
1. অন্য কোনো `/etc/nginx/sites-*` ফাইল, `/srv/*` ফোল্ডার, docker container বা systemd service ধরবে না।
2. nginx বদলালে আগে `nginx -t`, pass করলে তবেই `systemctl reload nginx` (restart নয়)।
3. System package install/upgrade (`apt`) করবে না। Server-এ `make` নেই — `deploy/vps/deploy.sh` সরাসরি command চালায়।
4. `data/` আর `.env` কখনো মুছবে না বা overwrite করবে না। ডেটা মুছতে হলে আগে `cp data/sardar.db data/sardar.db.bak-<time>`।
5. Port: 8001/8002 (local), 8220 (public)। নতুন port লাগলে আগে `ss -tlnp` দেখে নাও।
6. Freeze-এর পর শুধু frozen commit deploy হবে; server-এ বসে কোড/prompt বদলানো নিষেধ।

## Deploy (Milon)
```bash
bash deploy/vps/deploy.sh                          # origin/main
REF=origin/milon/observe bash deploy/vps/deploy.sh # অন্য branch
```
Script যা করে: `git archive` (শুধু committed কোড, uncommitted কাজ যায় না) → scp → extract → pip install → fixtures কপি → migrate → `npm ci && npm run build` → তিনটা service restart → `/api/ready` চেক।

## অপারেশন
```bash
# email/password বদলানো: token = sha256("sardar-ops-ai:<email lowercase>:<password>")-এর প্রথম ৩২ hex
T=$(printf 'sardar-ops-ai:%s:%s' 'demo@mucse.acllubricants.com' 'NEW_PASSWORD' | sha256sum | cut -c1-32)
sed -i "s/\"[0-9a-f]\{32\}\" 1;/\"$T\" 1;/" /etc/nginx/sardar-ops-ai-auth.conf && nginx -t && systemctl reload nginx
systemctl status sardar-api@8001 sardar-api@8002 sardar-worker
journalctl -u sardar-api@8001 -f            # log
journalctl -u sardar-worker -f
tail -f /var/log/nginx/sardar-ops-ai-domain.access.log
systemctl stop sardar-api@8001              # R17 demo: একটা instance kill, UI চলতে থাকবে
systemctl start sardar-api@8001
```

## বাকি কাজ
- [ ] `.env`-এ আসল `ANTHROPIC_API_KEY` বসানো (এখন `reasoning: rules` fallback চলছে)
- [x] Sign-in page (cookie session, nginx), logo, presenter auto-fill link
- [ ] R7 OTel/Prometheus stack VPS-এ লাগলে: docker compose শুধু `127.0.0.1` port-এ bind করে, অন্য container-এর সাথে port মিলিয়ে নিয়ে
