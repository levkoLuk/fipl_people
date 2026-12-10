#!/usr/bin/env bash
# deploy/bootstrap.sh — one-time FIPLHub production VM bootstrap.
#
# Run as root from a reviewed checkout of the exact commit being installed:
#   sudo bash deploy/bootstrap.sh --host HOST --email EMAIL --repo URL \
#     --env-file FILE --policy-labels FILE
#
# This script only automates the documented administrator steps. It copies the
# reviewed deploy files into their fixed root-owned paths; it never executes
# project code as root. Secrets are read from files, never from argv. The app
# cannot rewrite systemd units, nginx config, sudoers or the migration policy.
set -euo pipefail

log()  { printf '\n== %s ==\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: sudo bash deploy/bootstrap.sh --host HOST --email EMAIL --repo URL [options]

  --host HOST              public DNS name (TLS + nginx server_name)
  --email EMAIL            Let's Encrypt account email
  --repo URL               git origin URL for /srv/fiplhub/repo
  --source DIR             reviewed checkout (default: parent of this script)
  --sha SHA                release to bootstrap (default: source HEAD)
  --env-file FILE          prepared production env (required unless --generate-env)
  --generate-env           write /etc/fiplhub/app.env template and skip deploy
  --policy-labels FILE     reviewed app.migration labels (required for first deploy)
  --backup-dir DIR         backup mount path (default /var/lib/postgresql/fiplhub-backups)
  --backup-size SIZE       loopback image size if not pre-mounted (default 10G)
  --require-backup-mount   require an existing mount; do not create a loopback image
  --ci-pubkey "ssh-ed25519 ..."  use an existing CI key (else generate)
  --known-hosts-file FILE  pinned host key lines (default: local ssh host keys)
  --skip-deploy            configure everything, do not deploy
  --skip-certbot           skip issuance/renewal setup (certificate must exist)
  --allow-other-os         skip the Ubuntu 24.04 check
EOF
}

HOST=""; EMAIL=""; REPO_URL=""; SOURCE=""; SHA=""; ENV_FILE=""; LABELS=""
BACKUP_DIR="/var/lib/postgresql/fiplhub-backups"; BACKUP_SIZE="10G"
REQUIRE_BACKUP_MOUNT=0; CI_PUBKEY=""; KNOWN_HOSTS_FILE=""
DO_DEPLOY=1; GEN_ENV=0; SKIP_CERTBOT=0; ALLOW_OS=0

while (($#)); do
  case "$1" in
    --host) HOST=${2:?--host requires a value}; shift 2;;
    --email) EMAIL=${2:?--email requires a value}; shift 2;;
    --repo) REPO_URL=${2:?--repo requires a value}; shift 2;;
    --source) SOURCE=${2:?--source requires a value}; shift 2;;
    --sha) SHA=${2:?--sha requires a value}; shift 2;;
    --env-file) ENV_FILE=${2:?--env-file requires a value}; shift 2;;
    --generate-env) GEN_ENV=1; shift;;
    --policy-labels) LABELS=${2:?--policy-labels requires a value}; shift 2;;
    --backup-dir) BACKUP_DIR=${2:?--backup-dir requires a value}; shift 2;;
    --backup-size) BACKUP_SIZE=${2:?--backup-size requires a value}; shift 2;;
    --require-backup-mount) REQUIRE_BACKUP_MOUNT=1; shift;;
    --ci-pubkey) CI_PUBKEY=${2:?--ci-pubkey requires a value}; shift 2;;
    --known-hosts-file) KNOWN_HOSTS_FILE=${2:?--known-hosts-file requires a value}; shift 2;;
    --skip-deploy) DO_DEPLOY=0; shift;;
    --skip-certbot) SKIP_CERTBOT=1; shift;;
    --allow-other-os) ALLOW_OS=1; shift;;
    -h|--help) usage; exit 0;;
    *) die "unknown argument: $1";;
  esac
done

[[ $EUID -eq 0 ]] || die "run as root"
SOURCE=${SOURCE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
if [[ -z $HOST || -z $EMAIL || -z $REPO_URL ]]; then
  usage
  die "missing --host, --email or --repo"
fi
[[ $HOST =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]] || die "invalid --host"
[[ $EMAIL == *@*.* ]] || die "invalid --email"
[[ $BACKUP_DIR =~ ^/[A-Za-z0-9._/-]+$ ]] || die "invalid --backup-dir"
[[ $BACKUP_SIZE =~ ^[0-9]+[KMGTP]$ ]] || die "invalid --backup-size (e.g. 10G)"

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
for bin in git nginx certbot psql createdb runuser setfacl sed tr awk stat \
           ssh-keygen sshd curl openssl visudo mkfs.ext4 truncate mount; do
  command -v "$bin" >/dev/null 2>&1 || die "missing dependency: $bin"
done
for path in /usr/bin/python3.12 /usr/bin/pg_dump /usr/bin/pg_restore \
            /usr/bin/mountpoint /usr/bin/sudo /usr/bin/systemctl; do
  [[ -x $path ]] || die "missing required path: $path"
done
python3.12 -c 'import venv' >/dev/null 2>&1 || die "python3.12-venv is not installed"

if [[ $ALLOW_OS == 0 ]]; then
  . /etc/os-release
  [[ ${ID:-} == ubuntu && ${VERSION_ID:-} == 24.04 ]] \
    || die "expected Ubuntu 24.04; pass --allow-other-os to override"
fi

git -C "$SOURCE" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || die "--source is not a git checkout"
if ! git -C "$SOURCE" diff --quiet || ! git -C "$SOURCE" diff --cached --quiet; then
  die "source checkout has uncommitted changes"
fi
HEAD_SHA=$(git -C "$SOURCE" rev-parse HEAD)
SHA=${SHA:-$HEAD_SHA}
[[ $SHA == "$HEAD_SHA" ]] \
  || die "--sha must match --source HEAD ($HEAD_SHA); check out the reviewed commit"
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || die "invalid --sha"
for f in deploy/control.py deploy/entrypoint.py deploy/migration_policy.py \
         deploy/classify_migrations.py deploy/runtime.py deploy/smoke.py \
         deploy/transaction.py deploy/sudoers \
         deploy/certbot-renew-hook requirements-prod.lock; do
  [[ -f $SOURCE/$f ]] || die "--source is missing $f"
done

APP_ENV=/etc/fiplhub/app.env
HOST_ENV=/etc/fiplhub/host.env
POLICY=/etc/fiplhub/compatible-migrations.json
if [[ -L $APP_ENV ]]; then die "$APP_ENV must not be a symlink"; fi
if [[ -L $POLICY ]]; then die "$POLICY must not be a symlink"; fi

# ---------------------------------------------------------------------------
# Users and directories
# ---------------------------------------------------------------------------
log "users and directories"
ensure_user() {
  local u=$1 home=$2 shell=$3
  id -u "$u" >/dev/null 2>&1 || \
    useradd --system --home-dir "$home" --create-home --shell "$shell" "$u"
}
ensure_user fiplhub     /var/lib/fiplhub        /usr/sbin/nologin
ensure_user fipl-deploy /var/lib/fiplhub-deploy /usr/sbin/nologin
ensure_user fipl-ci     /var/lib/fiplhub-ci     /bin/sh

install -d -o root -g fiplhub -m 0750 /etc/fiplhub
install -d -o root -g root -m 0755 /usr/local/lib/fiplhub
install -d -o fipl-deploy -g fipl-deploy -m 0755 /srv/fiplhub /srv/fiplhub/releases
install -d -o fipl-deploy -g fipl-deploy -m 0700 /var/lib/fiplhub-deploy
install -d -o fiplhub -g fiplhub -m 0700 /var/lib/fiplhub
install -d -o root -g root -m 0755 /var/lib/letsencrypt
install -d -o root -g root -m 0755 /etc/nginx/snippets /etc/letsencrypt/renewal-hooks/deploy

setup_backup_volume() {
  if mountpoint -q "$BACKUP_DIR"; then
    mode=$(stat -c '%a' "$BACKUP_DIR")
    (( (8#$mode & 8#077) == 0 )) \
      || die "mounted $BACKUP_DIR must not be group/world accessible (chmod 700)"
    return
  fi
  if [[ $REQUIRE_BACKUP_MOUNT == 1 ]]; then
    die "$BACKUP_DIR is not a mountpoint; mount the backup volume first or drop --require-backup-mount"
  fi
  if [[ -e $BACKUP_DIR && ! -d $BACKUP_DIR ]]; then
    die "$BACKUP_DIR exists but is not a directory"
  fi
  if [[ -d $BACKUP_DIR ]] && [[ -n $(ls -A "$BACKUP_DIR" 2>/dev/null) ]]; then
    die "$BACKUP_DIR is not empty and is not a mountpoint; refusing to hide its contents"
  fi

  install -d -o fipl-deploy -g fipl-deploy -m 0700 "$BACKUP_DIR"
  local image=/var/lib/fiplhub-backup.img
  if [[ ! -f $image ]]; then
    log "creating loopback backup image $image ($BACKUP_SIZE)"
    truncate -s "$BACKUP_SIZE" "$image" || die "could not create $image"
    chmod 0600 "$image"
    mkfs.ext4 -F -q "$image" || die "could not format $image"
  fi
  if ! grep -qE "^[^#]*[[:space:]]${BACKUP_DIR}[[:space:]]" /etc/fstab; then
    printf '%s %s ext4 loop,nofail 0 2\n' "$image" "$BACKUP_DIR" >> /etc/fstab
  fi
  systemctl daemon-reload || true
  mount "$BACKUP_DIR" || die "could not mount $BACKUP_DIR (is loop device support available?)"
  mountpoint -q "$BACKUP_DIR" || die "$BACKUP_DIR did not mount"
  chown fipl-deploy:fipl-deploy "$BACKUP_DIR"
  chmod 0700 "$BACKUP_DIR"
  warn "using loopback backup image $image (same disk); mount a real volume for durable backups"
}

setup_backup_volume

# ---------------------------------------------------------------------------
# Reviewed deploy machinery
# ---------------------------------------------------------------------------
log "install deploy scripts, units, sudoers, certbot hook"
install -o root -g root -m 0644 \
  "$SOURCE"/deploy/{entrypoint,migration_policy,classify_migrations,runtime,smoke,transaction}.py \
  /usr/local/lib/fiplhub/
install -o root -g root -m 0755 "$SOURCE"/deploy/control.py /usr/local/sbin/fiplhub-control
install -o root -g root -m 0644 "$SOURCE"/deploy/systemd/*.service /etc/systemd/system/
if [[ $BACKUP_DIR != /var/lib/postgresql/fiplhub-backups ]]; then
  sed -i "s|/var/lib/postgresql/fiplhub-backups|$BACKUP_DIR|g" \
    /etc/systemd/system/fiplhub-deploy@.service
  chown root:root /etc/systemd/system/fiplhub-deploy@.service
  chmod 0644 /etc/systemd/system/fiplhub-deploy@.service
fi
install -d -o root -g root -m 0755 /etc/systemd/system/nginx.service.d
install -o root -g root -m 0644 "$SOURCE"/deploy/systemd/nginx.service.d/fiplhub-recovery.conf \
  /etc/systemd/system/nginx.service.d/
visudo -cf "$SOURCE"/deploy/sudoers >/dev/null
install -o root -g root -m 0440 "$SOURCE"/deploy/sudoers /etc/sudoers.d/fiplhub
install -o root -g root -m 0750 "$SOURCE"/deploy/certbot-renew-hook \
  /etc/letsencrypt/renewal-hooks/deploy/fiplhub
systemctl daemon-reload

# ---------------------------------------------------------------------------
# Environment files
# ---------------------------------------------------------------------------
log "environment files"
printf 'FIPLHUB_PUBLIC_HOST=%s\nFIPLHUB_BACKUP_DIR=%s\nGIT_TERMINAL_PROMPT=0\n' \
  "$HOST" "$BACKUP_DIR" > "$HOST_ENV"
chown root:fipl-deploy "$HOST_ENV"
chmod 0640 "$HOST_ENV"

if [[ -n $ENV_FILE ]]; then
  [[ -f $ENV_FILE ]] || die "--env-file not found: $ENV_FILE"
  if [[ $ENV_FILE != "$APP_ENV" ]]; then
    install -o root -g fiplhub -m 0640 "$ENV_FILE" "$APP_ENV"
  fi
elif [[ $GEN_ENV == 1 ]]; then
  if [[ -e $APP_ENV ]]; then
    die "$APP_ENV already exists; edit it instead of using --generate-env"
  fi
  secret=$(python3.12 -c 'import secrets;print(secrets.token_urlsafe(64))')
  dbpass=$(openssl rand -hex 24)
  (
    umask 077
    cat > "$APP_ENV" <<EOF
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=$secret
DJANGO_ALLOWED_HOSTS=$HOST
DJANGO_CSRF_TRUSTED_ORIGINS=https://$HOST

DJANGO_DB_ENGINE=postgresql
POSTGRES_DB=fiplpeople
POSTGRES_USER=fiplpeople
POSTGRES_PASSWORD=$dbpass
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
POSTGRES_SSLMODE=prefer

DJANGO_MEDIA_STORAGE=yandex
YANDEX_STORAGE_PUBLIC_BUCKET=
YANDEX_STORAGE_PRIVATE_BUCKET=
YANDEX_STORAGE_ACCESS_KEY_ID=
YANDEX_STORAGE_SECRET_ACCESS_KEY=
YANDEX_STORAGE_REGION=ru-central1

ALLOWED_EMAIL_DOMAIN=g.nsu.ru
GOOGLE_OAUTH_CLIENT_ID=
GOOGLE_OAUTH_CLIENT_SECRET=
EOF
  )
  chown root:fiplhub "$APP_ENV"
  chmod 0640 "$APP_ENV"
  warn "wrote $APP_ENV template; fill Yandex/Google values, then rerun with --env-file"
  DO_DEPLOY=0
else
  die "provide --env-file or --generate-env"
fi

sed -i 's/\r$//' "$APP_ENV"
chown root:fiplhub "$APP_ENV"
chmod 0640 "$APP_ENV"
if grep -q '^export ' "$APP_ENV"; then
  die "$APP_ENV must not use 'export' (systemd EnvironmentFile)"
fi

env_get() {
  local v
  v=$(awk -v k="$1" -F= '$1==k{sub(/^[^=]*=/,""); print; exit}' "$APP_ENV")
  v=${v%$'\r'}
  v=${v#[\"\']}
  v=${v%[\"\']}
  printf '%s' "$v"
}

if [[ $DO_DEPLOY == 1 ]]; then
  [[ $(env_get DJANGO_DEBUG) == false ]]          || die "DJANGO_DEBUG must be false"
  [[ $(env_get DJANGO_DB_ENGINE) == postgresql ]] || die "DJANGO_DB_ENGINE must be postgresql"
  [[ $(env_get DJANGO_MEDIA_STORAGE) == yandex ]] || die "DJANGO_MEDIA_STORAGE must be yandex"
  for k in DJANGO_SECRET_KEY POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD \
           YANDEX_STORAGE_PUBLIC_BUCKET YANDEX_STORAGE_PRIVATE_BUCKET \
           YANDEX_STORAGE_ACCESS_KEY_ID YANDEX_STORAGE_SECRET_ACCESS_KEY; do
    [[ -n "$(env_get "$k")" ]] || die "missing $k in $APP_ENV"
  done

  secret=$(env_get DJANGO_SECRET_KEY)
  [[ ${#secret} -ge 50 ]] || warn "DJANGO_SECRET_KEY shorter than 50 characters"
  bucket_re='^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$'
  [[ $(env_get YANDEX_STORAGE_PUBLIC_BUCKET) =~ $bucket_re ]] \
    || die "YANDEX_STORAGE_PUBLIC_BUCKET is not a bucket name"
  [[ $(env_get YANDEX_STORAGE_PRIVATE_BUCKET) =~ $bucket_re ]] \
    || die "YANDEX_STORAGE_PRIVATE_BUCKET is not a bucket name"
  [[ $(env_get YANDEX_STORAGE_PUBLIC_BUCKET) != "$(env_get YANDEX_STORAGE_PRIVATE_BUCKET)" ]] \
    || die "public and private Yandex buckets must differ"

  host_re=${HOST//./\\.}
  awk -F= -v k=DJANGO_ALLOWED_HOSTS '$1==k{sub(/^[^=]*=/,""); print}' "$APP_ENV" \
    | grep -Eq "(^|,[[:space:]]*)${host_re}([[:space:]]*,|$)" \
    || die "DJANGO_ALLOWED_HOSTS must contain $HOST"
  awk -F= -v k=DJANGO_CSRF_TRUSTED_ORIGINS '$1==k{sub(/^[^=]*=/,""); print}' "$APP_ENV" \
    | grep -q "https://$HOST" \
    || die "DJANGO_CSRF_TRUSTED_ORIGINS must contain https://$HOST"
fi

setfacl -m u:fipl-deploy:rx /etc/fiplhub
setfacl -m u:fipl-deploy:r "$APP_ENV" "$HOST_ENV"

# ---------------------------------------------------------------------------
# PostgreSQL role and database
# ---------------------------------------------------------------------------
DB_NAME=$(env_get POSTGRES_DB)
DB_USER=$(env_get POSTGRES_USER)
DB_PASS=$(env_get POSTGRES_PASSWORD)
if [[ -n $DB_NAME && -n $DB_USER && -n $DB_PASS ]]; then
  log "PostgreSQL role and database"
  [[ $DB_NAME =~ ^[a-z_][a-z0-9_]*$ && $DB_USER =~ ^[a-z_][a-z0-9_]*$ ]] \
    || die "POSTGRES_DB and POSTGRES_USER must be lowercase identifiers"
  if runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -qx 1; then
    warn "role $DB_USER already exists; password is left unchanged"
  else
    runuser -u postgres -- psql -v ON_ERROR_STOP=1 -v role="$DB_USER" -v pw="$DB_PASS" <<'SQL'
CREATE ROLE :"role" LOGIN PASSWORD :'pw';
SQL
  fi
  if ! runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -qx 1; then
    runuser -u postgres -- createdb -O "$DB_USER" "$DB_NAME"
  fi
fi

# ---------------------------------------------------------------------------
# Bare origin repository
# ---------------------------------------------------------------------------
log "origin repository"
if ! runuser -u fipl-deploy -- git -C /srv/fiplhub/repo rev-parse --git-dir >/dev/null 2>&1; then
  runuser -u fipl-deploy -- git init --bare /srv/fiplhub/repo
fi
if ! runuser -u fipl-deploy -- git -C /srv/fiplhub/repo remote get-url origin >/dev/null 2>&1; then
  runuser -u fipl-deploy -- git -C /srv/fiplhub/repo remote add origin "$REPO_URL"
else
  current_url=$(runuser -u fipl-deploy -- git -C /srv/fiplhub/repo remote get-url origin)
  [[ $current_url == "$REPO_URL" ]] \
    || warn "origin is $current_url, not $REPO_URL; leaving it unchanged"
fi
runuser -u fipl-deploy -- env GIT_TERMINAL_PROMPT=0 \
  git -C /srv/fiplhub/repo fetch --no-tags origin refs/heads/main \
  || die "git fetch failed; configure a read-only origin credential for fipl-deploy"
FETCHED=$(runuser -u fipl-deploy -- git -C /srv/fiplhub/repo rev-parse 'FETCH_HEAD^{commit}')
[[ $FETCHED == "$SHA" ]] || die "$SHA is not the current origin/main tip ($FETCHED)"

# ---------------------------------------------------------------------------
# Bootstrap migration policy
# ---------------------------------------------------------------------------
log "migration policy"
write_policy() {
  local labels_file=$1
  SHA="$SHA" LABELS_FILE="$labels_file" POLICY="$POLICY" python3.12 - <<'PY'
import json, os, sys, tempfile
path = os.environ["POLICY"]
sha = os.environ["SHA"]
labels = [line.strip() for line in open(os.environ["LABELS_FILE"], encoding="utf-8") if line.strip()]
if not labels:
    sys.exit("empty migration label list")
data = {"releases": {}, "bootstrap": {}}
if os.path.exists(path):
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
if not isinstance(data, dict):
    sys.exit("migration policy must be a JSON object")
data.setdefault("releases", {})
data.setdefault("bootstrap", {})[sha] = labels
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
with os.fdopen(fd, "w", encoding="utf-8") as stream:
    json.dump(data, stream, indent=2, sort_keys=True)
    stream.write("\n")
os.replace(tmp, path)
os.chmod(path, 0o644)
PY
  chown root:root "$POLICY"
  chmod 0644 "$POLICY"
}

policy_records_sha() {
  POLICY="$POLICY" SHA="$SHA" python3.12 - <<'PY'
import json, os, sys
try:
    with open(os.environ["POLICY"], encoding="utf-8") as stream:
        data = json.load(stream)
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if os.environ["SHA"] in data.get("bootstrap", {}) else 1)
PY
}

if [[ $DO_DEPLOY == 0 ]]; then
  warn "skipping bootstrap migration policy; the deploy run will require --policy-labels"
elif [[ -n $LABELS ]]; then
  [[ -s $LABELS ]] || die "--policy-labels file is empty"
  bad=$(grep -vE '^[A-Za-z0-9_]+\.[A-Za-z0-9_]+$' "$LABELS" || true)
  [[ -z ${bad//[[:space:]]/} ]] || die "--policy-labels contains invalid labels"
  write_policy "$LABELS"
elif policy_records_sha; then
  log "policy already records $SHA"
else
  die "first deploy requires --policy-labels FILE (labels from 'showmigrations --plan' after review)"
fi

# ---------------------------------------------------------------------------
# nginx and TLS
# ---------------------------------------------------------------------------
log "nginx and TLS"
for template in fiplhub-logging.conf fiplhub-proxy.conf \
                fiplhub-bootstrap.conf.example fiplhub.conf.example; do
  [[ -f $SOURCE/deploy/nginx/$template ]] || die "missing nginx template: $template"
done
install -o root -g root -m 0644 "$SOURCE"/deploy/nginx/fiplhub-logging.conf \
  /etc/nginx/conf.d/00-fiplhub-logging.conf
sed "s|__PUBLIC_HOST__|$HOST|g" "$SOURCE"/deploy/nginx/fiplhub-proxy.conf \
  > /etc/nginx/snippets/fiplhub-proxy.conf
chown root:root /etc/nginx/snippets/fiplhub-proxy.conf
chmod 0644 /etc/nginx/snippets/fiplhub-proxy.conf

cert_dir=/etc/letsencrypt/live/$HOST
if [[ ! -f $cert_dir/fullchain.pem ]]; then
  [[ $SKIP_CERTBOT == 0 ]] || die "--skip-certbot requires an existing certificate for $HOST"
  sed "s|__PUBLIC_HOST__|$HOST|g" "$SOURCE"/deploy/nginx/fiplhub-bootstrap.conf.example \
    > /etc/nginx/sites-available/fiplhub
  chown root:root /etc/nginx/sites-available/fiplhub
  chmod 0644 /etc/nginx/sites-available/fiplhub
  ln -sfn /etc/nginx/sites-available/fiplhub /etc/nginx/sites-enabled/fiplhub
  nginx -t || die "nginx rejected the bootstrap vhost"
  systemctl reload nginx
  certbot certonly --webroot -w /var/lib/letsencrypt -d "$HOST" \
    -m "$EMAIL" --agree-tos --non-interactive \
    || die "certificate issuance failed (check DNS and inbound TCP 80)"
fi

sed "s|__PUBLIC_HOST__|$HOST|g" "$SOURCE"/deploy/nginx/fiplhub.conf.example \
  > /etc/nginx/sites-available/fiplhub
chown root:root /etc/nginx/sites-available/fiplhub
chmod 0644 /etc/nginx/sites-available/fiplhub
ln -sfn /etc/nginx/sites-available/fiplhub /etc/nginx/sites-enabled/fiplhub
nginx -t || die "nginx rejected the TLS vhost"
systemctl reload nginx

if [[ $SKIP_CERTBOT == 0 ]]; then
  systemctl enable --now certbot.timer \
    || warn "certbot.timer is not available; enable certificate renewal manually"
  certbot renew --dry-run || warn "certbot renew --dry-run failed; investigate renewal"
else
  warn "skipping certbot timer setup (--skip-certbot)"
fi

# ---------------------------------------------------------------------------
# Recovery unit and first deploy
# ---------------------------------------------------------------------------
systemctl enable --now fiplhub-recover.service

if [[ $DO_DEPLOY == 1 ]]; then
  log "bootstrap deploy $SHA"
  if [[ -f /var/lib/fiplhub-deploy/last-good.json ]]; then
    warn "a release already exists; skipping the bootstrap deploy"
  else
    /usr/local/sbin/fiplhub-control deploy "$SHA"
  fi
  grep -q "\"$SHA\"" /var/lib/fiplhub-deploy/last-good.json \
    || die "deployment did not record $SHA as known-good"
  systemctl enable --now fiplhub.service
  ready=$(curl -fsS --resolve "$HOST:443:127.0.0.1" "https://$HOST/_ops/ready/" \
    | tr -d '\r\n') || die "readiness request failed"
  [[ $ready == "$SHA" ]] || die "readiness returned '$ready', expected $SHA"
  log "readiness OK: $ready"
else
  warn "skipping the first deploy (--skip-deploy/--generate-env)"
fi

# ---------------------------------------------------------------------------
# CI SSH identity (fipl-ci)
# ---------------------------------------------------------------------------
log "CI SSH identity (fipl-ci)"
CI_HOME=/var/lib/fiplhub-ci
install -d -o fipl-ci -g fipl-ci -m 0700 "$CI_HOME/.ssh"
chmod go-w "$CI_HOME"
KEYDIR=/root/fiplhub-ci
install -d -m 0700 "$KEYDIR"

if [[ -n $CI_PUBKEY ]]; then
  pub=$CI_PUBKEY
  warn "using the supplied public key; add the matching private key to GitHub yourself"
else
  [[ -f $KEYDIR/id_ed25519 ]] \
    || ssh-keygen -q -t ed25519 -N '' -C "fiplhub-ci@$HOST" -f "$KEYDIR/id_ed25519"
  pub=$(cat "$KEYDIR/id_ed25519.pub")
fi

printf 'restrict,command="/usr/bin/python3.12 -I /usr/local/lib/fiplhub/entrypoint.py" %s\n' \
  "$pub" > "$CI_HOME/.ssh/authorized_keys"
chown -R fipl-ci:fipl-ci "$CI_HOME/.ssh"
chmod 0600 "$CI_HOME/.ssh/authorized_keys"

KNH=/root/fiplhub-deploy-known-hosts
if [[ -n $KNOWN_HOSTS_FILE ]]; then
  [[ -f $KNOWN_HOSTS_FILE ]] || die "--known-hosts-file not found"
  install -o root -g root -m 0600 "$KNOWN_HOSTS_FILE" "$KNH"
else
  : > "$KNH"
  for key in /etc/ssh/ssh_host_*_key.pub; do
    [[ -e $key ]] || continue
    printf '%s %s\n' "$HOST" "$(cat "$key")" >> "$KNH"
  done
  [[ -s $KNH ]] || die "no local SSH host keys; supply --known-hosts-file"
  chown root:root "$KNH"
  chmod 0600 "$KNH"
fi

SSHD_DROPIN=/etc/ssh/sshd_config.d/60-fiplhub-ci.conf
install -d -o root -g root -m 0755 /etc/ssh/sshd_config.d
cat > "$SSHD_DROPIN" <<'EOF'
Match User fipl-ci
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    AuthenticationMethods publickey
EOF
SSHD_BIN=$(command -v sshd)
if ! "$SSHD_BIN" -t; then
  rm -f "$SSHD_DROPIN"
  die "sshd rejected the fipl-ci drop-in; removed it"
fi
grep -qE '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/' /etc/ssh/sshd_config \
  || warn "sshd_config does not include sshd_config.d; apply the Match block manually"
systemctl reload ssh 2>/dev/null || systemctl reload sshd

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
log "done"
cat <<EOF
Set these in GitHub (Settings -> Secrets and variables -> Actions):

  gh variable set DEPLOY_HOST --body "$HOST"
  gh variable set DEPLOY_USER --body "fipl-ci"
  gh secret set DEPLOY_KNOWN_HOSTS < $KNH
EOF
if [[ -n $CI_PUBKEY ]]; then
  echo '  gh secret set DEPLOY_SSH_KEY < /path/to/matching-private-key'
else
  echo "  gh secret set DEPLOY_SSH_KEY < $KEYDIR/id_ed25519"
  echo "  # upload it, then remove the server copy: shred -u $KEYDIR/id_ed25519"
fi
cat <<EOF

Still manual and intentionally not automated:
  1. Yandex: two distinct buckets, public GetObject only for static/*, service-account keys.
  2. Google OAuth client and callback https://$HOST/account/google/callback/.
  3. Protect main (required checks + CODEOWNERS) and restrict the "production"
     environment to main; do not add required reviewers.
  4. Deploy a SECOND reviewed origin/main SHA, then:
       gh variable set ENABLE_PRODUCTION_DEPLOY --body true
  5. Keep TCP 80/443 open and configure external HTTPS/certificate-expiry alerts.

Bootstrap SHA: $SHA
EOF
