#!/usr/bin/env bash
# =============================================================================
#  🧪 AliDeals-Proxmox – Mock-Harness
#  Testet install/alideals.sh End-to-End gegen eine gemockte Proxmox-Umgebung:
#   - `unshare -rm` mappt den Harness-User auf root (EUID-Prüfung des Scripts)
#   - pct/qm/pveam/pvesm/pvesh/curl/sleep als Mocks (Fakebin), echte Binaries
#     per Symlink (env -i, um Profil-Funktionen wie grep→ugrep zu meiden)
#  Usage: bash harness/run.sh [-v]   (Exit 0 = alle Cases grün)
# =============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
INSTALLER="$REPO_ROOT/install/alideals.sh"
[[ -f "$INSTALLER" ]] || { echo "✘ Installer fehlt: $INSTALLER"; exit 1; }

WORK_DIR="$(mktemp -d /tmp/alideals-harness.XXXXXX)"
KEEP="${HARNESS_KEEP:-0}"
cleanup() {
  if [[ "$KEEP" == "1" ]]; then echo "(Behalten: $WORK_DIR)"; else rm -rf "$WORK_DIR"; fi
}
trap cleanup EXIT

STATE="$WORK_DIR/state"
HOSTBIN="$WORK_DIR/bin-host"
mkdir -p "$STATE" "$HOSTBIN"
export MOCK_STATE_DIR="$STATE"
export REPO_ROOT

PASS=0; FAIL=0; CUR=""; OUT=""; RC=0; CASE_DIR=""

pass() { PASS=$((PASS+1)); echo "  ✔ $CUR – $1"; return 0; }
fail() { FAIL=$((FAIL+1)); echo "  ✘ $CUR – $1"; [[ -n "${2:-}" ]] && echo "      ↳ $2"; return 0; }
t() { CUR="$1"; CASE_DIR=$(mktemp -d "$WORK_DIR/case.XXXXXX"); echo "→ $CUR"; }

# ── Echte Binaries in die Fakebin verlinken ─────────────────────────────────
realbin() { env -i /bin/sh -c "command -v $1" || { echo "✘ real binary fehlt: $1" >&2; exit 1; }; }
link_real() {
  local dest="$1"; shift
  local b
  for b in "$@"; do ln -sf "$(realbin "$b")" "$dest/$b"; done
}
link_real "$HOSTBIN" bash sh env awk sed grep cut head tail tr mktemp tee openssl \
  seq cat mv cp rm mkdir chmod dirname basename sort uniq readlink date printf ls touch stat uname

cat > "$WORK_DIR/mock-sleep" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$WORK_DIR/mock-sleep"
ln -sf "$WORK_DIR/mock-sleep" "$HOSTBIN/sleep"

# ── Mock: pct ───────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-pct" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
mkdir -p "$STATE"
cmd="${1:-}"; shift || true
printf 'pct %s %s\n' "$cmd" "$*" >> "$STATE/calls.log"

case "$cmd" in
  list)
    echo "VMID       Status     Lock         Name"
    echo "--------------------------------------------"
    cat "$STATE/list.txt" 2>/dev/null || true
    ;;
  status)
    id="${1:-}"
    if [[ -f "$STATE/$id.status" ]]; then
      printf 'status: %s\n' "$(cat "$STATE/$id.status")"
      exit 0
    fi
    if grep -q "^$id " "$STATE/list.txt" 2>/dev/null; then
      echo "status: running"
      exit 0
    fi
    exit 255
    ;;
  create)
    id="${1:-}"; shift || true
    printf '%s\n' "$*" > "$STATE/$id.create_args"
    hostname="alideals"; rootfs=""; net0=""
    args=("$@")
    for ((i = 0; i < ${#args[@]}; i++)); do
      case "${args[$i]}" in
        --hostname) hostname="${args[$((i + 1))]:-}" ;;
        --rootfs)   rootfs="${args[$((i + 1))]:-}" ;;
        --net0)     net0="${args[$((i + 1))]:-}" ;;
      esac
    done
    ip="10.120.5.$((id % 250 + 1))"
    if [[ -f "$STATE/create_fail" ]]; then
      echo "mock: pct create absichtlich fehlgeschlagen" >&2
      exit 1
    fi
    if [[ -f "$STATE/create_fail_partial" ]]; then
      echo "stopped" > "$STATE/$id.status"
      echo "$hostname" > "$STATE/$id.hostname"
      echo "$ip" > "$STATE/$id.ip"
      echo "$id stopped - $hostname" >> "$STATE/list.txt"
      echo "mock: pct create halb erstellt" >&2
      exit 1
    fi
    echo "running" > "$STATE/$id.status"
    echo "$hostname" > "$STATE/$id.hostname"
    echo "$ip" > "$STATE/$id.ip"
    echo "$id running - $hostname" >> "$STATE/list.txt"
    printf '%s\n' "$rootfs" > "$STATE/$id.rootfs"
    printf '%s\n' "$net0" > "$STATE/$id.net0"
    ;;
  start)
    id="${1:-}"
    if [[ ! -f "$STATE/$id.status" ]] && ! grep -q "^$id " "$STATE/list.txt" 2>/dev/null; then
      echo "mock: Container $id existiert nicht" >&2
      exit 255
    fi
    echo "running" > "$STATE/$id.status"
    if grep -q "^$id " "$STATE/list.txt" 2>/dev/null; then
      awk -v id="$id" '$1==id {$2="running"; print; next} {print}' "$STATE/list.txt" > "$STATE/list.tmp" && mv "$STATE/list.tmp" "$STATE/list.txt"
    else
      echo "$id running - $(cat "$STATE/$id.hostname" 2>/dev/null || echo alideals)" >> "$STATE/list.txt"
    fi
    ;;
  stop)
    id="${1:-}"
    if [[ -f "$STATE/$id.status" ]]; then
      echo "stopped" > "$STATE/$id.status"
      awk -v id="$id" '$1==id {$2="stopped"; print; next} {print}' "$STATE/list.txt" > "$STATE/list.tmp" 2>/dev/null && mv "$STATE/list.tmp" "$STATE/list.txt"
    fi
    ;;
  destroy)
    id="${1:-}"
    if [[ -f "$STATE/destroy_fail" ]]; then exit 1; fi
    awk -v id="$id" '$1!=id {print}' "$STATE/list.txt" > "$STATE/list.tmp" 2>/dev/null && mv "$STATE/list.tmp" "$STATE/list.txt"
    rm -f "$STATE/$id.status" "$STATE/$id.ip" "$STATE/$id.hostname" "$STATE/$id.active" \
          "$STATE/$id.env" "$STATE/$id.version" "$STATE/$id.static" "$STATE/$id.extension" \
          "$STATE/$id.adminpw" "$STATE/$id.rootfs" "$STATE/$id.net0" "$STATE/$id.create_args"
    ;;
  push)
    src="${2:-}"; dst="${3:-}"
    mkdir -p "$STATE/pushed"
    cp "$src" "$STATE/pushed/$(basename "$dst")"
    ;;
  config)
    id="${1:-}"
    echo "hostname: $(cat "$STATE/$id.hostname" 2>/dev/null || echo alideals)"
    echo "rootfs: local-lvm:8"
    ;;
  exec)
    id="${1:-}"; shift || true
    if [[ "${1:-}" == "--" ]]; then shift; fi
    if [[ "${1:-}" == "env" ]]; then
      shift
      while [[ $# -gt 0 && "$1" == *=* ]]; do export "$1"; shift; done
    fi
    cmd2="${1:-}"; shift || true
    case "$cmd2" in
      hostname)
        if [[ -f "$STATE/no_hostname_ip" ]]; then exit 0; fi
        cat "$STATE/$id.ip" 2>/dev/null || echo "10.120.5.$((id % 250 + 1))"
        ;;
      getent)
        if [[ -f "$STATE/dns-broken" && ! -f "$STATE/dns-fixed" ]]; then exit 2; fi
        exit 0
        ;;
      cat)
        if [[ "${1:-}" == *admin-pass* ]]; then
          [[ -s "$STATE/$id.adminpw" ]] || exit 1
          cat "$STATE/$id.adminpw"
        elif [[ -f "$STATE/$id.env" ]]; then
          cat "$STATE/$id.env"
        else
          exit 1
        fi
        ;;
      test)
        if [[ "$*" == *"static/index.html"* ]]; then
          if [[ -f "$STATE/no_static" || ! -f "$STATE/$id.static" ]]; then exit 1; fi
          exit 0
        fi
        if [[ "$*" == *"extension/manifest.json"* ]]; then
          if [[ ! -f "$STATE/$id.extension" ]]; then exit 1; fi
          exit 0
        fi
        exit 0
        ;;
      bash)
        script="$*"
        if [[ "$script" == *"setup-inner.sh"* ]]; then
          if [[ -f "$STATE/setup_fail" ]]; then
            echo "mock: setup-inner.sh absichtlich fehlgeschlagen" >&2
            exit 1
          fi
          printf '%s\n' "${PORT:-8796}" > "$STATE/$id.port"
          printf '%s\n' "${PORT:-8796}" > "$STATE/last_inner_port"
          if [[ -n "${ADMIN_PASSWORD:-}" ]]; then
            printf '%s\n' "$ADMIN_PASSWORD" > "$STATE/$id.adminpw"
            echo "set" > "$STATE/last_inner_admin_set"
          else
            echo "empty" > "$STATE/last_inner_admin_set"
          fi
          [[ -s "$STATE/$id.adminpw" ]] || echo "fallback-pass" > "$STATE/$id.adminpw"
          cat > "$STATE/$id.env" <<ENV
ALIDEALS_PORT=${PORT:-8796}
ALIDEALS_DATA_DIR=/var/lib/alideals
ALIDEALS_DB_PATH=/var/lib/alideals/alideals.db
ALIDEALS_ADMIN_USER=admin
ENV
          if [[ ! -f "$STATE/no_static" ]]; then touch "$STATE/$id.static"; fi
          if [[ ! -f "$STATE/no_extension" ]]; then touch "$STATE/$id.extension"; fi
          echo "1.0.0" > "$STATE/$id.version"
          touch "$STATE/$id.active"
          echo "mock: setup-inner.sh ausgeführt (Port ${PORT:-?}, TZ ${TZ_NAME:-?}, Quelle ${SOURCE_TARBALL_URL:-?})"
          exit 0
        fi
        if [[ "$script" == *"dhclient-enter-hooks"* ]]; then exit 0; fi
        exit 0
        ;;
      sh)
        script="$*"
        if [[ "$script" == *"nameserver"* && "$script" == *"resolv.conf"* ]]; then
          touch "$STATE/dns-fixed"
          echo "mock: Fallback-Nameserver geschrieben"
          exit 0
        fi
        if [[ "$script" == *".env.runtime"* ]]; then
          cat "$STATE/$id.env" 2>/dev/null || true
          exit 0
        fi
        if [[ "$script" == *".version"* ]]; then
          cat "$STATE/$id.version" 2>/dev/null || true
          exit 0
        fi
        if [[ "$script" == *"du -sh"* ]]; then
          echo "512K"
          exit 0
        fi
        if [[ "$script" == *"journalctl"* || "$script" == *"ss -tlnp"* ]]; then
          echo "mock: keine Listener/Logs"
          exit 0
        fi
        echo "mock sh"
        exit 0
        ;;
      systemctl)
        sub="${1:-}"
        if [[ "$sub" == "is-active" ]]; then
          quiet=0
          for a in "$@"; do [[ "$a" == "--quiet" ]] && quiet=1; done
          if [[ -f "$STATE/$id.active" ]]; then
            [[ "$quiet" == "0" ]] && echo "active"
            exit 0
          fi
          [[ "$quiet" == "0" ]] && echo "inactive"
          exit 3
        fi
        echo "mock systemctl $*"
        exit 0
        ;;
      curl)
        if [[ "$*" == *"%{http_code}"* ]]; then
          if [[ -f "$STATE/health_fail" ]]; then echo "000"; else echo "200"; fi
          exit 0
        fi
        exit 0
        ;;
      journalctl)
        echo "mock journalctl: keine Einträge"
        exit 0
        ;;
      *)
        echo "mock pct exec($id): $cmd2 $*"
        exit 0
        ;;
    esac
    ;;
  *)
    echo "mock pct: $cmd $*"
    ;;
esac
exit 0
MOCK
chmod +x "$WORK_DIR/mock-pct"
ln -sf "$WORK_DIR/mock-pct" "$HOSTBIN/pct"

# ── Mock: qm ────────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-qm" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
cmd="${1:-}"; shift || true
printf 'qm %s %s\n' "$cmd" "$*" >> "$STATE/calls.log"
case "$cmd" in
  status)
    id="${1:-}"
    if grep -q "^$id " "$STATE/qm-list.txt" 2>/dev/null; then echo "status: stopped"; exit 0; fi
    exit 255
    ;;
  list)
    echo "      VMID NAME                 STATUS     MEM(MB)    BOOTDISK(GB) PID"
    cat "$STATE/qm-list.txt" 2>/dev/null || true
    ;;
esac
exit 0
MOCK
chmod +x "$WORK_DIR/mock-qm"
ln -sf "$WORK_DIR/mock-qm" "$HOSTBIN/qm"

# ── Mock: pveam ─────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-pveam" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
printf 'pveam %s\n' "$*" >> "$STATE/calls.log"
case "${1:-}" in
  list)
    cat "$STATE/templates.list" 2>/dev/null || true
    ;;
  available)
    if [[ -f "$STATE/templates.avail" ]]; then
      while IFS= read -r tpl; do
        [[ -n "$tpl" ]] && printf 'system  %s\n' "$tpl"
      done < "$STATE/templates.avail"
    fi
    ;;
  update)
    exit 0
    ;;
  download)
    storage="${2:-local}"
    tpl="${3:-}"
    if [[ -n "$tpl" && ! -f "$STATE/download_fail" ]]; then
      echo "${storage}:vztmpl/$tpl" >> "$STATE/templates.list"
    fi
    ;;
esac
exit 0
MOCK
chmod +x "$WORK_DIR/mock-pveam"
ln -sf "$WORK_DIR/mock-pveam" "$HOSTBIN/pveam"

# ── Mock: pvesm ─────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-pvesm" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
printf 'pvesm %s\n' "$*" >> "$STATE/calls.log"
if [[ "${1:-}" == "status" ]]; then
  content="rootdir"
  prev=""
  for a in "$@"; do
    [[ "$prev" == "--content" ]] && content="$a"
    prev="$a"
  done
  echo "Name             Type     Status           Total            Used       Available        %"
  if [[ "$content" == "vztmpl" ]]; then
    echo "local dir active 100 10 90 10%"
  elif [[ -f "$STATE/storage.txt" ]]; then
    while read -r n t _rest; do
      [[ -n "$n" ]] && echo "$n $t active 100 10 90 10%"
    done < "$STATE/storage.txt"
  fi
fi
exit 0
MOCK
chmod +x "$WORK_DIR/mock-pvesm"
ln -sf "$WORK_DIR/mock-pvesm" "$HOSTBIN/pvesm"

# ── Mock: pvesh ─────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-pvesh" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
printf 'pvesh %s\n' "$*" >> "$STATE/calls.log"
if [[ "$*" == *"nextid"* ]]; then
  if [[ -f "$STATE/nextid.txt" ]]; then cat "$STATE/nextid.txt"; else printf '"200"\n'; fi
fi
exit 0
MOCK
chmod +x "$WORK_DIR/mock-pvesh"
ln -sf "$WORK_DIR/mock-pvesh" "$HOSTBIN/pvesh"

# ── Mock: curl ──────────────────────────────────────────────────────────────
cat > "$WORK_DIR/mock-curl" <<'MOCK'
#!/usr/bin/env bash
set -u
STATE="${MOCK_STATE_DIR:?}"
printf 'curl %s\n' "$*" >> "$STATE/calls.log"
if [[ "$*" == *"%{http_code}"* ]]; then
  if [[ -f "$STATE/host_curl_fail" || -f "$STATE/health_fail" ]]; then echo "000"; else echo "200"; fi
  exit 0
fi
out=""; prev=""
for a in "$@"; do
  if [[ "$prev" == "-o" ]]; then out="$a"; fi
  prev="$a"
done
if [[ -n "$out" && "$out" != "/dev/null" ]]; then
  echo "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItestkey test@example" > "$out"
fi
exit 0
MOCK
chmod +x "$WORK_DIR/mock-curl"
ln -sf "$WORK_DIR/mock-curl" "$HOSTBIN/curl"

# Root simulieren (unshare -rm), PATH mit den Mocks voranstellen.
export PATH="$HOSTBIN:$PATH"
if [[ "$(id -u)" -ne 0 ]] && command -v unshare >/dev/null 2>&1 && unshare -rm true 2>/dev/null; then
  CAN_UNSHARE=1
  RUN_PREFIX=(unshare -rm bash "$INSTALLER")
else
  CAN_UNSHARE=0
  RUN_PREFIX=(bash "$INSTALLER")
fi

# ── Zustand & Assertions ────────────────────────────────────────────────────
reset_state() {
  rm -rf "$STATE"
  mkdir -p "$STATE"
  : > "$STATE/list.txt"
  : > "$STATE/qm-list.txt"
  : > "$STATE/calls.log"
  : > "$STATE/templates.list"
  printf 'debian-12-standard_12.12-1_amd64.tar.zst\ndebian-13-standard_13.2-1_amd64.tar.zst\ndebian-13-standard_13.2-1_arm64.tar.zst\n' > "$STATE/templates.avail"
  printf 'local dir\nlocal-lvm lvmthin\n' > "$STATE/storage.txt"
}

run() {
  OUT="$CASE_DIR/out-$RANDOM.log"
  set +e
  "${RUN_PREFIX[@]}" "$@" >"$OUT" 2>&1 </dev/null
  RC=$?
  set -e
}

run_oneliner() {
  # Simuliert bash -c "$(wget -qLO - ...alideals.sh)" -- --status
  local script
  script=$(cat "$INSTALLER")
  OUT="$CASE_DIR/out-$RANDOM.log"
  set +e
  if [[ "$CAN_UNSHARE" == "1" ]]; then
    unshare -rm bash -c "$script" -- "$@" >"$OUT" 2>&1 </dev/null
  else
    bash -c "$script" -- "$@" >"$OUT" 2>&1 </dev/null
  fi
  RC=$?
  set -e
}

seed_ct() {
  local id="$1" hostname="$2" state="${3:-running}" port="${4:-8796}" adminpw="${5:-TestPw123}" version="${6:-1.0.0}"
  echo "$state" > "$STATE/$id.status"
  echo "$hostname" > "$STATE/$id.hostname"
  echo "10.120.5.$((id % 250 + 1))" > "$STATE/$id.ip"
  echo "$id $state - $hostname" >> "$STATE/list.txt"
  printf 'ALIDEALS_PORT=%s\nALIDEALS_DATA_DIR=/var/lib/alideals\nALIDEALS_ADMIN_USER=admin\n' "$port" > "$STATE/$id.env"
  echo "$version" > "$STATE/$id.version"
  printf '%s\n' "$adminpw" > "$STATE/$id.adminpw"
  touch "$STATE/$id.static" "$STATE/$id.extension"
  if [[ "$state" == "running" ]]; then touch "$STATE/$id.active"; fi
}

assert_exit() { if [[ "$RC" == "$1" ]]; then pass "exit=$RC"; else fail "exit=$RC (erwartet $1)"; fi; }
assert_nonzero() { if [[ "$RC" != "0" ]]; then pass "exit=$RC (≠0)"; else fail "exit=0 (Fehler erwartet)"; fi; }
assert_out() { if /bin/grep -qF -- "$1" "$OUT" 2>/dev/null; then pass "Ausgabe enthält: $1"; else fail "Ausgabe enthält NICHT: $1"; fi; }
assert_oregex() { if /bin/grep -qE -- "$1" "$OUT" 2>/dev/null; then pass "Ausgabe matcht: $1"; else fail "Ausgabe matcht NICHT: $1"; fi; }
assert_no_out() { if /bin/grep -qF -- "$1" "$OUT" 2>/dev/null; then fail "Ausgabe enthält (sollte nicht): $1"; else pass "Ausgabe enthält nicht: $1"; fi; }
assert_calls() {
  local want="$1" needle="$2" got=0
  got=$(/bin/grep -cF -- "$needle" "$STATE/calls.log" 2>/dev/null || true)
  if (( got >= want )); then pass "Calls ≥${want}: ${needle} (ist ${got})"; else fail "Calls <${want}: ${needle} (ist ${got})"; fi
}
assert_no_calls() {
  local needle="$1" got=0
  got=$(/bin/grep -cF -- "$needle" "$STATE/calls.log" 2>/dev/null || true)
  if (( got == 0 )); then pass "keine Calls: ${needle}"; else fail "Calls vorhanden (sollte 0): ${needle} (ist ${got})"; fi
}
assert_fcontains() {
  if [[ -f "$1" ]] && /bin/grep -qF -- "$2" "$1"; then pass "$(basename "$1") enthält: $2"; else fail "$(basename "$1") enthält NICHT: $2"; fi
}
assert_exists() { if [[ -e "$1" ]]; then pass "existiert: ${1#"$STATE"/}"; else fail "fehlt: ${1#"$STATE"/}"; fi; }

# ══════════════════════════ A. Hilfe & Validierung ══════════════════════════
t "A1 --help"
reset_state
run --help
assert_exit 0
assert_out "AliDeals – Proxmox-VE-Installer"
assert_out "--update"
assert_out "--port"

t "A2 Ungültiger Port"
reset_state
run --port 80
assert_nonzero
assert_out "Ungültiger Port"

t "A3 Ungültige CT-ID"
reset_state
run --id abc
assert_nonzero
assert_out "CT-ID muss numerisch sein"

t "A4 Gateway ohne statische IP"
reset_state
run --gateway 10.0.0.1
assert_nonzero
assert_out "--gateway erfordert eine statische IP"

t "A5 Unbekannte Option"
reset_state
run --quatsch
assert_nonzero
assert_out "Unbekannte Option"

t "A6 Disk zu klein"
reset_state
run --rootfs 2
assert_nonzero
assert_out "mindestens 4 GB"

t "A7 Update + Uninstall kombiniert"
reset_state
run --update --uninstall
assert_nonzero
assert_out "können nicht kombiniert werden"

# ══════════════════════════ B. Happy Path ═══════════════════════════════════
t "B1 Installation (Happy Path)"
reset_state
run --non-interactive
assert_exit 0
assert_out "Container 200 erstellt"
assert_out "Service alideals läuft"
assert_out "Frontend vorhanden"
assert_out "Chrome-Erweiterung vorhanden"
assert_out "HTTP 200 auf /api/health"
assert_out "AliDeals ist bereit"
assert_out "-- --status"
assert_out "-- --update"
assert_out "-- --uninstall"
assert_out "Benutzer: admin"
assert_out "Admin-PW:"
assert_out "http://10.120.5.201:8796"
assert_calls 1 "pct create 200"
assert_calls 1 "pct push 200"
assert_calls 1 "bash /root/setup-inner.sh"
assert_calls 1 "pveam download local debian-13-standard_13.2-1_amd64.tar.zst"
assert_fcontains "$STATE/200.create_args" "--rootfs local-lvm:8"
assert_fcontains "$STATE/200.create_args" "--unprivileged 1"
assert_fcontains "$STATE/200.create_args" "--features nesting=1,keyctl=1"
assert_fcontains "$STATE/200.create_args" "--onboot 1"
assert_fcontains "$STATE/200.create_args" "vztmpl/debian-13-standard_13.2-1_amd64.tar.zst"
admin_pw=$(cat "$STATE/200.adminpw")
assert_out "Admin-PW:     ${admin_pw}"
assert_exists "$STATE/pushed/setup-inner.sh"

t "B2 Explizite Optionen + statische IP"
reset_state
run --id 250 --hostname mydeals --port 9000 --cores 1 --memory 1024 --rootfs 6 \
    --ip 10.0.0.5/24 --gateway 10.0.0.1 --non-interactive
assert_exit 0
assert_out "http://10.0.0.5:9000"
assert_fcontains "$STATE/250.create_args" "--hostname mydeals"
assert_fcontains "$STATE/250.create_args" "--cores 1"
assert_fcontains "$STATE/250.create_args" "--memory 1024"
assert_fcontains "$STATE/250.create_args" "--rootfs local-lvm:6"
assert_fcontains "$STATE/250.create_args" "ip=10.0.0.5/24,gw=10.0.0.1"
assert_fcontains "$STATE/250.env" "ALIDEALS_PORT=9000"

t "B3 Thin-Pool bevorzugt, vorhandenes Template"
reset_state
printf 'local dir\n' > "$STATE/storage.txt"
echo "local:vztmpl/debian-13-standard_13.2-1_amd64.tar.zst" > "$STATE/templates.list"
run --non-interactive
assert_exit 0
assert_fcontains "$STATE/200.create_args" "--rootfs local:8"
assert_no_calls "pveam download"
assert_out "Template (vorhanden): local:vztmpl/debian-13-standard_13.2-1_amd64.tar.zst"

t "B4 Bestehender Container verweigert Neuinstallation"
reset_state
seed_ct 205 alideals
run --non-interactive
assert_nonzero
assert_out "existiert bereits"
assert_out "--update"
assert_no_calls "pct create"

t "B5 --force löscht bestehenden Container und installiert neu"
reset_state
seed_ct 205 alideals
run --force --non-interactive
assert_exit 0
assert_calls 1 "pct destroy 205 --purge"
assert_calls 1 "pct create 205"
assert_out "AliDeals ist bereit"

t "B6 Belegte ID durch VM wird abgelehnt"
reset_state
echo "230 testvm running 1024 8" > "$STATE/qm-list.txt"
run --id 230 --non-interactive
assert_nonzero
assert_out "bereits belegt"
assert_no_calls "pct create"

t "B7 pct create scheitert halb -> automatisches Aufräumen"
reset_state
touch "$STATE/create_fail_partial"
run --non-interactive
assert_nonzero
assert_out "unvollständigen Container 200"
assert_calls 1 "pct destroy 200 --purge"
assert_out "FEHLER"

t "B8 DNS-Fallback bei gestörtem DNS"
reset_state
touch "$STATE/dns-broken"
run --non-interactive
assert_exit 0
assert_out "DNS-Fallback"
assert_exists "$STATE/dns-fixed"
assert_calls 1 "resolv.conf"

t "B9 Frontend fehlt -> Verifikation schlägt fehl"
reset_state
touch "$STATE/no_static"
run --non-interactive
assert_nonzero
assert_out "Frontend fehlt"
assert_out "FEHLER"

# ══════════════════════════ C. Update / Status / Uninstall ══════════════════
t "C1 --update startet gestoppten CT, übernimmt Port, behält Passwort"
reset_state
seed_ct 210 alideals stopped 9001 "AltPw456"
run --update
assert_exit 0
assert_calls 1 "pct start 210"
assert_out "http://10.120.5.211:9001"
assert_out "Admin-PW:     AltPw456"
assert_fcontains "$STATE/last_inner_port" "9001"
assert_fcontains "$STATE/last_inner_admin_set" "empty"
assert_no_calls "pct destroy"
assert_no_calls "pct create"
assert_out "Update abgeschlossen"

t "C2 --update mit explizitem Port"
reset_state
seed_ct 210 alideals running 8796 "AltPw456"
run --update --port 9002
assert_exit 0
assert_fcontains "$STATE/last_inner_port" "9002"
assert_out "http://10.120.5.211:9002"

t "C3 --update: kein Container"
reset_state
run --update
assert_nonzero
assert_out "Kein Container mit Hostname 'alideals'"

t "C4 --status"
reset_state
seed_ct 210 alideals running 8796 "AltPw456" "1.2.3"
run --status
assert_exit 0
assert_out "Service:    alideals läuft (Port 8796)"
assert_out "Version:    AliDeals v1.2.3"
assert_out "Web-UI:     http://10.120.5.211:8796  (HTTP 200)"
assert_out "Daten:      /var/lib/alideals"

t "C5 --status bei gestopptem CT"
reset_state
seed_ct 210 alideals stopped 8796 "AltPw456"
run --status
assert_exit 0
assert_out "nicht gestartet"
assert_no_calls "pct start"

t "C6 --uninstall ohne Bestätigung bricht ab"
reset_state
seed_ct 210 alideals running
run --uninstall
assert_nonzero
assert_out "Keine Bestätigung"
assert_no_calls "pct destroy"

t "C7 --uninstall --yes löscht Container"
reset_state
seed_ct 210 alideals running
run --uninstall --yes
assert_exit 0
assert_calls 1 "pct destroy 210 --purge"
assert_out "Container 210 gelöscht"

t "C8 Einzeiler-Argumente: -- --update"
reset_state
seed_ct 210 alideals running 8796 "AltPw456"
run -- --update
assert_exit 0
assert_out "Update abgeschlossen"

t "C9 bash -c-Muster: \$0=-- wird korrekt geparst"
reset_state
seed_ct 210 alideals running 8796 "AltPw456" "2.0.0"
run_oneliner --status
assert_exit 0
assert_out "Version:    AliDeals v2.0.0"
assert_out "Service:    alideals läuft"

# ══════════════════════════ Abschluss ═══════════════════════════════════════
echo ""
echo "═══════════════════════════════════════════"
echo "  PASS: ${PASS}   FAIL: ${FAIL}"
echo "═══════════════════════════════════════════"
if (( FAIL > 0 )); then exit 1; fi
exit 0
