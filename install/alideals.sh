#!/usr/bin/env bash
# =============================================================================
#  🎯 AliDeals – One-Click-Installer (Proxmox VE)
#  Repo: https://github.com/HatchetMan111/AliDealServer
#
#  Erstellt einen unprivilegierten LXC-Container und installiert AliDeals:
#  Dealradar & Zoll-Optimierer für AliExpress (Landed Cost, Warenart-Bündelung,
#  Watchlist, Preisalarme, Cron-Jobs, Chrome-Erweiterung).
#
#  Architektur im Container:
#    - Python-venv (FastAPI + uvicorn, Port 8796) inkl. SQLite-Datenbank
#    - React/Vite-Frontend als vorgebautes dist/ (kein Node/Chromium im Container)
#    - Chrome-Erweiterung (MV3) unter /opt/alideals/extension
#    - systemd-Service alideals.service (User alideals, Restart=always)
#    - Daten in /var/lib/alideals (bleiben bei --update erhalten)
#
#  Installation (auf dem Proxmox-Host als root):
#    bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)"
#
#  Mit Optionen (direkt hinter dem schließenden Anführungszeichen):
#    ... " --id 210 --port 8796 --memory 2048 --ip 192.168.1.50/24 --gateway 192.168.1.1
#
#  Update / Status / Deinstall / Debug:
#    ... " --update   |   ... " --status   |   ... " --uninstall   |   ... " --debug
# =============================================================================

# shellcheck disable=SC1111  # deutsche Anführungszeichen („…“) sind Absicht
set -Eeuo pipefail

# ── Defaults / Metadaten ────────────────────────────────────────────────────
INSTALLER_VERSION="1.0.1"
APP_NAME="AliDeals"
APP_SLUG="alideals"
SERVICE_NAME="alideals"
INSTALL_DIR="/opt/alideals"
DATA_DIR="/var/lib/alideals"
HEALTH_PATH="/api/health"
APP_PORT="${PORT:-8796}"
PORT_SET="false"
REPO_OWNER="HatchetMan111"
REPO_NAME="AliDealServer"
REPO_BRANCH="main"
SOURCE_TARBALL_URL="${SOURCE_TARBALL_URL:-https://codeload.github.com/${REPO_OWNER}/${REPO_NAME}/tar.gz/refs/heads/${REPO_BRANCH}}"
TZ_NAME="${TZ_NAME:-Europe/Berlin}"
ADMIN_USER="admin"

# shellcheck disable=SC2016  # Absicht: Literal für Ausgabe/Hinweise
ONE_LINER='bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)"'

# Container-Defaults: Python-Backend + vorgebautes Frontend
CT_ID="${CTID:-}"
CT_HOSTNAME="${CT_HOSTNAME:-alideals}"
CT_STORAGE="${STORAGE:-}"          # leer = automatisch (Thin-Pool bevorzugt)
CT_ROOTFS="${DISK:-8}"             # GB – Debian + venv + Daten
CT_CORES="${CPU:-2}"               # vCPU
CT_MEMORY="${RAM:-2048}"           # MB
CT_SWAP="${SWAP:-1024}"            # MB
CT_BRIDGE="${BRIDGE:-vmbr0}"
CT_IP="${STATIC_IP:-}"             # z. B. 192.168.1.50/24, leer = DHCP
CT_GATEWAY="${GATEWAY:-}"          # z. B. 192.168.1.1 (nur bei statischer IP)
CT_PASSWORD="${CT_PASSWORD:-}"
CT_SSHKEY="${SSHKEY:-}"            # Pfad ODER URL zu einer Public-Key-Datei
SSH_KEY_FILE=""
CT_UNPRIV="${UNPRIV:-1}"           # 1 = unprivileged (empfohlen), 0 = privileged
EXISTING_CT_ID=""

# Aktionen
UPDATE="false"
UNINSTALL="false"
STATUS_CHECK="false"
FORCE_RECREATE="false"
ASSUME_YES="false"

# Laufzeit-Zustand
TMP_DIR=""
CT_IP_ADDR=""
TEMPLATE_VOLID=""
TEMPLATE_STORAGE="local"
CURRENT_STAGE="Initialisierung"
ERROR_REPORTED="0"
TMP_DIR=$(mktemp -d /tmp/alideals-install.XXXXXX)

# ── Farben & Logging ────────────────────────────────────────────────────────
if [[ -t 1 ]]; then
  GN=$'\033[1;32m'; YW=$'\033[1;33m'; RD=$'\033[1;31m'
  BL=$'\033[1;34m'; CY=$'\033[1;36m'; BOLD=$'\033[1m'; CL=$'\033[0m'
else
  GN=""; YW=""; RD=""; BL=""; CY=""; BOLD=""; CL=""
fi
info()  { printf '%s[INFO]%s %s\n' "$BL" "$CL" "$*"; }
ok()    { printf '%s[ OK ]%s %s\n' "$GN" "$CL" "$*"; }
warn()  { printf '%s[WARN]%s %s\n' "$YW" "$CL" "$*" >&2; }
err()   { printf '%s[FAIL]%s %s\n' "$RD" "$CL" "$*" >&2; }
header(){ printf '\n%s━━━ %s ━━━%s\n' "$CY" "$*" "$CL"; }
die() {
  local line="${BASH_LINENO[0]:-$LINENO}"
  err "$*"
  if [[ "${ERROR_REPORTED:-0}" != "1" ]]; then
    on_error 1 "$line" "die: $*"
  fi
  exit 1
}

# ── Aufräumen & Fehlerkette ────────────────────────────────────────────────
cleanup() {
  if [[ -n "${TMP_DIR:-}" && -d "${TMP_DIR:-}" ]]; then
    rm -rf "$TMP_DIR"
  fi
}

on_error() {
  local exit_code=$1 line=$2 cmd=$3
  ERROR_REPORTED="1"
  trap - ERR
  {
    printf '\n==================== FEHLER ====================\n'
    printf 'Exit-Code : %s\n' "$exit_code"
    printf 'Zeile     : %s\n' "$line"
    printf 'Befehl    : %s\n' "$cmd"
    printf 'Phase     : %s\n' "$CURRENT_STAGE"
    printf 'CTID      : %s\n' "${CT_ID:-<noch nicht gesetzt>}"
    printf '================================================\n'
    if [[ -n "${CT_ID:-}" ]] && command -v pct >/dev/null 2>&1; then
      if pct status "$CT_ID" &>/dev/null; then
        printf '\n--- Container-Diagnose (%s) ---\n' "$CT_ID"
        pct status "$CT_ID" 2>&1 || true
        if pct status "$CT_ID" 2>/dev/null | grep -q running; then
          pct exec "$CT_ID" -- systemctl status "$SERVICE_NAME" --no-pager -l 2>&1 || true
          pct exec "$CT_ID" -- journalctl -u "$SERVICE_NAME" -n 30 --no-pager 2>&1 || true
        fi
      fi
    fi
    printf 'Container bleibt zur Inspektion bestehen:\n'
    printf '  pct enter %s\n' "${CT_ID:-<id>}"
    printf 'Für den vollen bash -x-Trace erneut mit --debug starten.\n'
  } >&2
}

on_exit() {
  local ec=$?
  if (( ec != 0 )) && [[ "${ERROR_REPORTED:-0}" != "1" ]]; then
    on_error "$ec" "${BASH_LINENO[0]:-$LINENO}" "(Exit ohne ERR-Trap)"
  fi
  cleanup
}
trap on_exit EXIT
trap 'on_error "$?" "$LINENO" "$BASH_COMMAND"' ERR

# ── Hilfe ───────────────────────────────────────────────────────────────────
usage() {
  cat <<EOF
${APP_NAME} – Proxmox-VE-Installer (v${INSTALLER_VERSION})

  bash alideals.sh [Optionen]

Aktion (ohne Angabe = Installation):
  --update             Vorhandene Installation aktualisieren (Code + Extension, Daten bleiben)
  --uninstall          Container stoppen und löschen (Daten gehen verloren)
  --status             Status der Installation anzeigen
  --debug              Bash-Trace (set -x) für vollständige Fehlersuche
  --non-interactive    Keine Rückfragen, Defaults + Umgebungsvariablen verwenden
  --yes, -y            Rückfragen überspringen (z. B. bei --uninstall)

Container:
  --id ID              Container-ID (Default: nächste freie ID)
  --hostname NAME      Container-Hostname (Default: ${CT_HOSTNAME})
  --storage NAME       Storage fürs rootfs (Default: automatisch, Thin-Pool bevorzugt)
  --rootfs GB          Disk-Größe in GB (Default: ${CT_ROOTFS})
  --cores N            vCPUs (Default: ${CT_CORES})
  --memory MB          RAM in MB (Default: ${CT_MEMORY})
  --swap MB            Swap in MB (Default: ${CT_SWAP})
  --bridge BR          Netzwerk-Bridge (Default: ${CT_BRIDGE})
  --ip CIDR            Statt DHCP, z. B. 192.168.1.50/24 (+ --gateway 192.168.1.1)
  --gateway GW         Gateway für statische IP
  --password PW        Root-Passwort des CTs (Default: automatisch generiert)
  --sshkey PFAD|URL    Public-Key-Datei oder URL – SSH-Login als root im CT
  --privileged         Privileged Container (nicht empfohlen)
  --unprivileged       Unprivileged Container (Default)
  --force              Vorhandenen CT gleichen Hostnamens löschen und neu anlegen
  --tz ZONE            Zeitzone im Container (Default: ${TZ_NAME})

App:
  --port PORT          Web-UI/API-Port im Container (Default: ${APP_PORT}, min. 1024)

Umgebungsvariablen: CTID CPU RAM DISK SWAP UNPRIV BRIDGE STATIC_IP GATEWAY
                    STORAGE CT_PASSWORD SSHKEY PORT TZ_NAME SOURCE_TARBALL_URL
EOF
}

# ── Argumente ───────────────────────────────────────────────────────────────
need_val() {
  if (( $2 < 2 )); then
    err "Option $1 braucht einen Wert."
    usage >&2
    exit 1
  fi
}

parse_args() {
  # ECHTES bash -c-Muster: Optionen hinter dem schließenden Anführungszeichen
  # landen als $0 beim Script – wieder einsortieren. Bei `bash -c "...script..." --
  # --force` ist $0 dagegen der Trenner "--" (die Optionen stehen schon in $@).
  if [[ "${0:-}" == --* && "${0:-}" != "--" ]]; then
    set -- "$0" "$@"
  fi

  local -a norm=()
  local a
  for a in "$@"; do
    if [[ "$a" == --*=* ]]; then
      norm+=("${a%%=*}" "${a#*=}")
    else
      norm+=("$a")
    fi
  done
  set -- ${norm[@]+"${norm[@]}"}

  while (($#)); do
    case "$1" in
      --id|--ctid)       need_val "$1" "$#"; CT_ID="$2"; shift 2 ;;
      --hostname)        need_val "$1" "$#"; CT_HOSTNAME="$2"; shift 2 ;;
      --storage)         need_val "$1" "$#"; CT_STORAGE="$2"; shift 2 ;;
      --rootfs)          need_val "$1" "$#"; CT_ROOTFS="$2"; shift 2 ;;
      --cores)           need_val "$1" "$#"; CT_CORES="$2"; shift 2 ;;
      --memory)          need_val "$1" "$#"; CT_MEMORY="$2"; shift 2 ;;
      --swap)            need_val "$1" "$#"; CT_SWAP="$2"; shift 2 ;;
      --bridge)          need_val "$1" "$#"; CT_BRIDGE="$2"; shift 2 ;;
      --ip)              need_val "$1" "$#"; CT_IP="$2"; shift 2 ;;
      --gateway)         need_val "$1" "$#"; CT_GATEWAY="$2"; shift 2 ;;
      --password)        need_val "$1" "$#"; CT_PASSWORD="$2"; shift 2 ;;
      --sshkey)          need_val "$1" "$#"; CT_SSHKEY="$2"; shift 2 ;;
      --port)            need_val "$1" "$#"; APP_PORT="$2"; PORT_SET="true"; shift 2 ;;
      --tz)              need_val "$1" "$#"; TZ_NAME="$2"; shift 2 ;;
      --privileged)      CT_UNPRIV="0"; shift ;;
      --unprivileged)    CT_UNPRIV="1"; shift ;;
      --force)           FORCE_RECREATE="true"; shift ;;
      --yes|-y)          ASSUME_YES="true"; shift ;;
      --non-interactive) ASSUME_YES="true"; shift ;;
      --update)          UPDATE="true"; shift ;;
      --uninstall)       UNINSTALL="true"; shift ;;
      --status)          STATUS_CHECK="true"; shift ;;
      --debug|-x)        set -x; shift ;;
      --)                shift ;;  # optionaler Trenner (z. B. bash script -- --force)
      -h|--help)         usage; exit 0 ;;
      -*)                err "Unbekannte Option: $1"; usage >&2; exit 1 ;;
      *)                 err "Unerwartetes Argument: $1"; usage >&2; exit 1 ;;
    esac
  done
}

validate_args() {
  local pair name val
  if ! [[ "$APP_PORT" =~ ^[0-9]+$ ]] || (( APP_PORT < 1024 || APP_PORT > 65535 )); then
    die "Ungültiger Port: '$APP_PORT' (1024–65535 erwartet; der Dienst läuft als non-root)."
  fi
  for pair in "CPU:$CT_CORES" "RAM:$CT_MEMORY" "Disk:$CT_ROOTFS" "Swap:$CT_SWAP"; do
    name="${pair%%:*}"
    val="${pair#*:}"
    if ! [[ "$val" =~ ^[0-9]+$ ]] || (( val < 1 )); then
      die "Ungültiger Wert für ${name}: '${val}' (positive Zahl erwartet)."
    fi
  done
  if (( CT_ROOTFS < 4 )); then
    die "Disk muss mindestens 4 GB groß sein (ist: ${CT_ROOTFS})."
  fi
  if [[ "$CT_UNPRIV" != "0" && "$CT_UNPRIV" != "1" ]]; then
    die "UNPRIV muss 0 oder 1 sein (ist: '$CT_UNPRIV')."
  fi
  if ! [[ "$CT_HOSTNAME" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]]; then
    die "Ungültiger Hostname '$CT_HOSTNAME' (nur a–z, 0–9 und -; max. 63 Zeichen)."
  fi
  if [[ ${#CT_HOSTNAME} -gt 63 ]]; then
    die "Hostname zu lang (max. 63 Zeichen)."
  fi
  if ! [[ "$CT_BRIDGE" =~ ^[A-Za-z0-9._-]+$ ]]; then
    die "Ungültige Bridge '$CT_BRIDGE'."
  fi
  if [[ -n "$CT_IP" ]]; then
    if ! [[ "$CT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; then
      die "Ungültige statische IP '$CT_IP' (CIDR erwartet, z. B. 192.168.1.50/24)."
    fi
    if [[ -n "$CT_GATEWAY" ]] && ! [[ "$CT_GATEWAY" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
      die "Ungültiges Gateway '$CT_GATEWAY' (IPv4 erwartet)."
    fi
  elif [[ -n "$CT_GATEWAY" ]]; then
    die "--gateway erfordert eine statische IP (--ip CIDR)."
  fi
  if [[ -n "$CT_ID" ]] && ! [[ "$CT_ID" =~ ^[0-9]+$ ]]; then
    die "CT-ID muss numerisch sein (ist: '$CT_ID')."
  fi
  if [[ -n "$TZ_NAME" ]] && ! [[ "$TZ_NAME" =~ ^[A-Za-z0-9_+./-]+$ ]]; then
    die "Ungültige Zeitzone '${TZ_NAME}'."
  fi
}

require_root() {
  if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
    die "Bitte als root ausführen (Proxmox-Shell oder sudo -i)."
  fi
}

require_pct() {
  if ! command -v pct >/dev/null 2>&1; then
    die "pct nicht gefunden – das Script muss auf einem Proxmox-VE-Host laufen."
  fi
}

# ── Proxmox-Helfer ──────────────────────────────────────────────────────────
id_in_use() {
  local id="$1"
  if pct status "$id" &>/dev/null; then return 0; fi
  if qm status "$id" &>/dev/null; then return 0; fi
  if pct list 2>/dev/null | awk -v id="$id" 'NR>1 && $1==id {found=1} END {exit !found}'; then return 0; fi
  if qm list 2>/dev/null | awk -v id="$id" '$1==id {found=1} END {exit !found}'; then return 0; fi
  return 1
}

find_ct_id_by_hostname() {
  local id="" candidate=""
  id=$(pct list 2>/dev/null \
    | awk -v h="$CT_HOSTNAME" 'NR>1 && $1 ~ /^[0-9]+$/ && $0 ~ ("(^|[[:space:]])" h "([[:space:]]|$)") {print $1; exit}')
  if [[ -z "$id" ]]; then
    # Fallback: echte Config prüfen (pct-list-Spalten können je nach PVE-Version abweichen)
    for candidate in $(pct list 2>/dev/null | awk 'NR>1 && $1 ~ /^[0-9]+$/ {print $1}'); do
      if pct config "$candidate" 2>/dev/null | grep -qx "hostname: ${CT_HOSTNAME}"; then
        id="$candidate"
        break
      fi
    done
  fi
  if [[ -n "$id" ]]; then printf '%s\n' "$id"; fi
}

find_free_id() {
  local id="" guard=0
  id=$(pvesh get /cluster/nextid --output-format json 2>/dev/null | tr -d '"[:space:]' || true)
  if ! [[ "$id" =~ ^[0-9]+$ ]] || (( id < 200 )); then id=200; fi
  while id_in_use "$id"; do
    id=$((id + 1))
    guard=$((guard + 1))
    if (( guard > 5000 )); then die "Keine freie Container-ID ab 200 gefunden."; fi
  done
  printf '%s\n' "$id"
}

get_ct_ip() {
  local id="$1"
  if [[ -n "${CT_IP_ADDR:-}" ]]; then echo "$CT_IP_ADDR"; return 0; fi
  if [[ -n "$CT_IP" ]]; then echo "${CT_IP%%/*}"; return 0; fi
  pct exec "$id" -- hostname -I 2>/dev/null | awk '{print $1}' || true
}

get_ct_port() {
  local id="$1" p=""
  p=$(pct exec "$id" -- sh -c 'cat /opt/alideals/.env.runtime 2>/dev/null' 2>/dev/null \
      | sed -n 's/^ALIDEALS_PORT=//p' | head -n1 | tr -d '[:space:]' || true)
  if [[ "$p" =~ ^[0-9]+$ ]]; then echo "$p"; fi
}

wait_for_ct_ip() {
  CURRENT_STAGE="Container-Start"
  local id="$1" i ip=""
  for ((i = 1; i <= 60; i++)); do
    if pct status "$id" 2>/dev/null | grep -q running; then
      if [[ -n "$CT_IP" ]]; then
        ip="${CT_IP%%/*}"
        break
      fi
      ip=$(pct exec "$id" -- hostname -I 2>/dev/null | awk '{print $1}' || true)
      if [[ -n "$ip" ]]; then break; fi
    fi
    sleep 1
  done
  if [[ -z "$ip" ]]; then
    pct status "$id" 2>&1 || true
    pct exec "$id" -- ip addr 2>&1 || true
    die "Container ${id} läuft nicht oder hat keine IPv4-Adresse erhalten."
  fi
  CT_IP_ADDR="$ip"
  ok "Container-IP: ${ip}"
}

verify_ct_started() {
  local id="$1" status="" i
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    status=$(pct status "$id" 2>/dev/null || true)
    if [[ "$status" == *running* ]]; then
      ok "Container ${id} läuft"
      return 0
    fi
    sleep 1
  done
  die "Container ${id} bleibt nach pct create gestoppt (Status: ${status:-unbekannt}).
  Mögliche Ursache: Template-Architektur passt nicht zur Host-Architektur ($(host_arch)) oder Speicher voll.
  Template: ${TEMPLATE_VOLID:-unbekannt}
  Debug: pct start ${id}; pct exec ${id} -- true"
}

verify_ct_dns() {
  CURRENT_STAGE="DNS-Prüfung"
  local id="$1" ok_count=0 tries=0 host_ns="" ns_list=""
  info "Prüfe DNS im Container (3x hintereinander) ..."
  while true; do
    if pct exec "$id" -- getent hosts codeload.github.com >/dev/null 2>&1; then
      ok_count=$((ok_count + 1))
      if (( ok_count >= 3 )); then
        ok "DNS im Container funktioniert (3x bestätigt)"
        return 0
      fi
    else
      ok_count=0
    fi
    tries=$((tries + 1))
    if (( tries >= 10 )); then break; fi
    sleep 2
  done

  host_ns=$(grep -h '^nameserver' /etc/resolv.conf 2>/dev/null | awk '{print $2}' | grep -v '^127\.' | head -n1 || true)
  ns_list="1.1.1.1 8.8.8.8 9.9.9.9"
  if [[ -n "$host_ns" ]]; then ns_list="${host_ns} ${ns_list}"; fi
  warn "DNS im Container gestört – schreibe Fallback-Nameserver (${ns_list}) nach /etc/resolv.conf"
  # shellcheck disable=SC2086  # ns_list ist eine bewusst leerzeichengetrennte Liste
  pct exec "$id" -- sh -c "printf 'nameserver %s\n' ${ns_list} > /etc/resolv.conf"
  pct exec "$id" -- bash -c 'mkdir -p /etc/dhcp/dhclient-enter-hooks.d && printf "make_resolv_conf() { :; }\n" > /etc/dhcp/dhclient-enter-hooks.d/no-dns'
  if pct exec "$id" -- getent hosts codeload.github.com >/dev/null 2>&1; then
    ok "DNS-Fallback aktiv – Auflösung funktioniert"
    return 0
  fi
  die "DNS im Container weiterhin ohne Funktion (auch mit Fallback).
  Prüfe: pct exec ${id} -- cat /etc/resolv.conf && pct exec ${id} -- ping -c2 1.1.1.1"
}

ensure_ct_running() {
  local id="$1" state=""
  state=$(pct status "$id" 2>/dev/null || echo "unknown")
  if [[ "$state" == *running* ]]; then return 0; fi
  warn "Container ${id} läuft nicht (Status: ${state}) – starte ihn ..."
  if ! pct start "$id"; then
    die "Container ${id} konnte nicht gestartet werden. Manuell prüfen: pct start ${id}"
  fi
  CT_IP_ADDR=""
  wait_for_ct_ip "$id"
}

resolve_ct_id_or_die() {
  if [[ -n "$CT_ID" ]]; then
    if ! [[ "$CT_ID" =~ ^[0-9]+$ ]]; then
      die "CT-ID '${CT_ID}' ist nicht numerisch."
    fi
    if ! id_in_use "$CT_ID"; then
      die "Container ${CT_ID} existiert nicht."
    fi
  else
    CT_ID=$(find_ct_id_by_hostname || true)
    if [[ -z "$CT_ID" ]]; then
      die "Kein Container mit Hostname '${CT_HOSTNAME}' gefunden.
  Installieren: ${ONE_LINER}"
    fi
  fi
}

resolve_sshkey() {
  if [[ -z "$CT_SSHKEY" ]]; then return 0; fi
  local src="$CT_SSHKEY"
  if [[ "$src" == http://* || "$src" == https://* ]]; then
    info "Lade SSH-Public-Key herunter ..."
    if ! curl -fsSL --retry 3 "$src" -o "$TMP_DIR/sshkey.pub"; then
      die "SSH-Key-URL nicht ladbar: ${src}"
    fi
  elif [[ -f "$src" ]]; then
    if ! cp "$src" "$TMP_DIR/sshkey.pub"; then
      die "SSH-Key-Datei nicht lesbar: ${src}"
    fi
  else
    die "SSH-Key-Datei nicht gefunden: ${src}"
  fi
  if [[ ! -s "$TMP_DIR/sshkey.pub" ]]; then
    die "SSH-Key-Datei ist leer: ${src}"
  fi
  SSH_KEY_FILE="$TMP_DIR/sshkey.pub"
  ok "SSH-Public-Key wird in den Container installiert"
}

# ── Storage: Thin-Pools zuerst ──────────────────────────────────────────────
select_storage() {
  CURRENT_STAGE="Storage-Auswahl"
  local listing="" name="" type=""
  listing=$(pvesm status --content rootdir 2>/dev/null || true)
  if [[ -z "$listing" ]]; then
    die "pvesm status --content rootdir lieferte keine Storage-Liste. Läuft das Script auf einem Proxmox-Host?"
  fi

  if [[ -n "$CT_STORAGE" ]]; then
    if ! awk 'NR>1 {print $1}' <<< "$listing" | grep -qx "$CT_STORAGE"; then
      die "Storage '${CT_STORAGE}' existiert nicht oder unterstützt kein rootdir (pvesm status --content rootdir)."
    fi
    ok "Storage (explizit): ${CT_STORAGE}"
    return 0
  fi

  local -a thin=() other=()
  while read -r name type; do
    [[ -n "$name" ]] || continue
    case "$type" in
      lvmthin|zfspool|btrfs) thin+=("$name") ;;
      dir|lvm)               other+=("$name") ;;
    esac
  done < <(LC_ALL=C awk 'NR>1 {print $1, $2}' <<< "$listing")

  if (( ${#thin[@]} > 0 )); then
    CT_STORAGE="${thin[0]}"
    info "Storage automatisch gewählt: ${CT_STORAGE} (Thin-Pool)"
  elif (( ${#other[@]} > 0 )); then
    for name in "${other[@]}"; do
      if [[ "$name" == "local-lvm" ]]; then CT_STORAGE="$name"; break; fi
    done
    if [[ -z "$CT_STORAGE" ]]; then CT_STORAGE="${other[0]}"; fi
    warn "Kein Thin-Pool verfügbar – nutze '${CT_STORAGE}' (${other[*]}). Prüfe den freien Platz!"
  else
    die "Kein Storage mit rootdir-Unterstützung gefunden (pvesm status --content rootdir)."
  fi
}

# ── Template (arch-bewusst, Debian 13 bevorzugt, 12 als Fallback) ───────────
host_arch() {
  local m=""
  m=$(uname -m 2>/dev/null || echo x86_64)
  case "$m" in
    x86_64|amd64) echo "amd64" ;;
    aarch64|arm64) echo "arm64" ;;
    *) echo "$m" ;;
  esac
}

pick_template_storage() {
  local names="" name=""
  names=$(LC_ALL=C pvesm status --content vztmpl 2>/dev/null | awk 'NR>1 {print $1}' || true)
  if [[ -n "$names" ]]; then
    while read -r name; do
      if [[ "$name" == "local" ]]; then TEMPLATE_STORAGE="local"; return 0; fi
    done <<< "$names"
    TEMPLATE_STORAGE=$(head -n1 <<< "$names")
  else
    TEMPLATE_STORAGE="local"
  fi
}

select_template() {
  CURRENT_STAGE="Template"
  local arch="" existing="" avail="" tpl="" ver="" pattern=""
  arch=$(host_arch)
  pick_template_storage
  info "Host-Architektur: ${arch}, Template-Storage: ${TEMPLATE_STORAGE}"

  for ver in 13 12; do
    existing=$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '{print $1}' \
      | grep -E "debian-${ver}[^ ]*standard[^ ]*_${arch}\\.tar" | sort -V | tail -n1 || true)
    if [[ -n "$existing" ]]; then
      TEMPLATE_VOLID="$existing"
      ok "Template (vorhanden): ${TEMPLATE_VOLID}"
      return 0
    fi
  done

  info "Aktualisiere Template-Liste (pveam update)"
  pveam update >/dev/null 2>&1 || true
  avail=$(pveam available --section system 2>/dev/null || true)
  if [[ -z "$avail" ]]; then
    avail=$(pveam available 2>/dev/null || true)
  fi

  for ver in 13 12; do
    pattern="debian-${ver}[^ ]*standard[^ ]*_${arch}\\.tar"
    tpl=$(LC_ALL=C awk '{print $2}' <<< "$avail" | grep -E "$pattern" | sort -V | tail -n1 || true)
    if [[ -n "$tpl" ]]; then break; fi
  done
  if [[ -z "$tpl" ]]; then
    die "Kein Debian-13/12-Template für Architektur '${arch}' in pveam available gefunden.
  Prüfe: pveam available --section system | grep debian
  (Kein Fallback auf fremde Architektur – ein arm64-Template startet auf x86_64 nicht.)"
  fi

  info "Lade Template ${tpl} nach ${TEMPLATE_STORAGE} ..."
  pveam download "$TEMPLATE_STORAGE" "$tpl" >/dev/null 2>&1 || true
  TEMPLATE_VOLID=$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '{print $1}' | grep -F "$tpl" | head -n1 || true)
  if [[ -z "$TEMPLATE_VOLID" ]]; then
    die "Template ${tpl} wurde nach dem Download nicht in '${TEMPLATE_STORAGE}' gefunden (pveam list ${TEMPLATE_STORAGE})."
  fi
  ok "Template geladen: ${TEMPLATE_VOLID}"
}

# ── Container ───────────────────────────────────────────────────────────────
create_container() {
  CURRENT_STAGE="Container-Erstellung"
  local ip_opt="dhcp" net="" desc="" create_out=""
  if [[ -n "$CT_IP" ]]; then
    ip_opt="$CT_IP"
    if [[ -n "$CT_GATEWAY" ]]; then ip_opt+=",gw=${CT_GATEWAY}"; fi
  fi
  net="name=eth0,bridge=${CT_BRIDGE},ip=${ip_opt}"
  desc="${APP_NAME} (${APP_SLUG}) – AliExpress Dealradar & Zoll-Optimierer"

  local -a args=(
    "$CT_ID" "$TEMPLATE_VOLID"
    --hostname "$CT_HOSTNAME"
    --cores "$CT_CORES"
    --memory "$CT_MEMORY"
    --swap "$CT_SWAP"
    --rootfs "${CT_STORAGE}:${CT_ROOTFS}"
    --net0 "$net"
    --unprivileged "$CT_UNPRIV"
    --features "nesting=1,keyctl=1"
    --onboot 1
    --start 1
    --password "$CT_PASSWORD"
    --description "$desc"
  )
  if [[ -n "$SSH_KEY_FILE" ]]; then
    args+=(--ssh-public-keys "$SSH_KEY_FILE")
  fi

  info "Erstelle Container ${CT_ID}: ${CT_CORES} vCPU, ${CT_MEMORY} MB RAM, ${CT_ROOTFS} GB Disk auf ${CT_STORAGE}, unprivileged=${CT_UNPRIV}"
  if ! create_out=$(pct create "${args[@]}" 2>&1); then
    printf '%s\n' "$create_out" >&2
    if pct status "$CT_ID" &>/dev/null; then
      warn "pct create hinterließ einen unvollständigen Container ${CT_ID} – räume auf ..."
      pct stop "$CT_ID" >/dev/null 2>&1 || true
      pct destroy "$CT_ID" --purge >/dev/null 2>&1 || true
    fi
    die "pct create ${CT_ID} fehlgeschlagen. Häufigste Ursachen: Storage voll, Storage unterstützt kein rootdir oder Template fehlt."
  fi
  ok "Container ${CT_ID} erstellt"
}

# ── In-Container-Setup-Script (idempotent) ──────────────────────────────────
# ACHTUNG: QUOTETER Heredoc ('INNEREOF') – nichts wird vom HOST-Script expandiert.
# Dynamische Werte kommen als Umgebungsvariablen via `pct exec -- env …`.
write_inner_script() {
  cat > "$TMP_DIR/setup-inner.sh" <<'INNEREOF'
#!/usr/bin/env bash
# =============================================================================
# AliDeals – In-Container-Setup (idempotent, safe für Update & Re-Run)
# Variablen via env: PORT, HOST_DNS, SOURCE_TARBALL_URL, TZ_NAME,
#                    ADMIN_PASSWORD (nur Erstinstallation; Datei im CT hat Vorrang)
# Daten in /var/lib/alideals bleiben bei einem Update unberührt.
# =============================================================================
set -Eeuo pipefail
trap 'echo "✘ Setup-Fehler: exit $? in Zeile $LINENO: $BASH_COMMAND" >&2' ERR
export DEBIAN_FRONTEND=noninteractive
export LC_ALL=C

err()  { echo "✘ $1" >&2; }
die()  { err "$1"; exit 1; }

: "${PORT:?PORT fehlt (env)}"
: "${HOST_DNS:?HOST_DNS fehlt (env)}"
: "${SOURCE_TARBALL_URL:?SOURCE_TARBALL_URL fehlt (env)}"
: "${TZ_NAME:=Europe/Berlin}"
: "${ADMIN_PASSWORD:=}"

APP_DIR=/opt/alideals
DATA_DIR=/var/lib/alideals
DB_FILE="$DATA_DIR/alideals.db"
ENV_FILE="$APP_DIR/.env.runtime"
PW_FILE=/root/alideals-admin-pass.txt
SERVICE_NAME=alideals

apt_get() {
  apt-get "$@" || apt-get -o APT::Sandbox::User=root "$@"
}

echo ">>> Pakete installieren (python3, venv, pip, curl, ca-certificates, tzdata) ..."
apt_get update -qq
apt_get install -y -qq python3 python3-venv python3-pip curl ca-certificates tzdata >/dev/null

echo ">>> Zeitzone setzen (${TZ_NAME}) ..."
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl set-timezone "${TZ_NAME}" >/dev/null 2>&1 || true
else
  ln -sf "/usr/share/zoneinfo/${TZ_NAME}" /etc/localtime 2>/dev/null || true
fi

echo ">>> Python-Version prüfen (>= 3.10 erforderlich) ..."
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python >= 3.10 nötig"' || die "Python zu alt."
echo "    Python $(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"

echo ">>> DNS festschreiben (DHCP-DNS ggf. unzuverlässig) ..."
mkdir -p /etc/dhcp/dhclient-enter-hooks.d
printf '# AliDeals: resolv.conf nicht von DHCP überschreiben lassen\nmake_resolv_conf() { :; }\n' > /etc/dhcp/dhclient-enter-hooks.d/no-dns
printf 'domain home.arpa\nsearch home.arpa\nnameserver %s\nnameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 9.9.9.9\n' "${HOST_DNS}" > /etc/resolv.conf

echo ">>> AliDeals-Quellcode von GitHub laden ..."
curl -fSL --retry 3 "${SOURCE_TARBALL_URL}" -o /tmp/alideals.tar.gz
rm -rf /tmp/alideals-src && mkdir -p /tmp/alideals-src
tar -xzf /tmp/alideals.tar.gz -C /tmp/alideals-src --strip-components=1
if [[ ! -d /tmp/alideals-src/app/backend/alideals ]]; then
  die "Unerwartete Repo-Struktur: app/backend/alideals fehlt im Tarball."
fi
if [[ ! -f /tmp/alideals-src/app/backend/alideals/static/index.html ]]; then
  die "Vorgebautes Frontend fehlt im Tarball (app/backend/alideals/static/index.html)."
fi
if [[ ! -f /tmp/alideals-src/extension/manifest.json ]]; then
  die "Chrome-Erweiterung fehlt im Tarball (extension/manifest.json)."
fi
if [[ ! -f /tmp/alideals-src/deploy/alideals.service ]]; then
  die "deploy/alideals.service fehlt im Tarball."
fi
if [[ ! -f /tmp/alideals-src/app/backend/requirements.txt ]]; then
  die "app/backend/requirements.txt fehlt im Tarball."
fi

echo ">>> Quellcode nach ${APP_DIR} kopieren (Daten in ${DATA_DIR} bleiben erhalten) ..."
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/backend.new" "$APP_DIR/extension.new"
mkdir -p "$APP_DIR/backend.new" "$APP_DIR/extension.new"
cp -a /tmp/alideals-src/app/backend/. "$APP_DIR/backend.new/"
cp -a /tmp/alideals-src/extension/. "$APP_DIR/extension.new/"
cp /tmp/alideals-src/deploy/alideals.service /etc/systemd/system/alideals.service
chmod 0644 /etc/systemd/system/alideals.service

# Dienst stoppen, bevor Code ausgetauscht wird (Update); beim Erstinstall ein No-op.
systemctl stop "$SERVICE_NAME" >/dev/null 2>&1 || true
rm -rf "$APP_DIR/backend.old" "$APP_DIR/extension.old"
if [[ -d "$APP_DIR/backend" ]]; then mv "$APP_DIR/backend" "$APP_DIR/backend.old"; fi
if [[ -d "$APP_DIR/extension" ]]; then mv "$APP_DIR/extension" "$APP_DIR/extension.old"; fi
mv "$APP_DIR/backend.new" "$APP_DIR/backend"
mv "$APP_DIR/extension.new" "$APP_DIR/extension"
rm -rf "$APP_DIR/backend.old" "$APP_DIR/extension.old"

echo ">>> Python-Umgebung anlegen + Abhängigkeiten installieren ..."
if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then
  python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet --no-cache-dir -r "$APP_DIR/backend/requirements.txt"
if ! "$APP_DIR/.venv/bin/python" -c 'import fastapi, uvicorn, httpx, croniter, cryptography, pydantic' 2>/dev/null; then
  die "Python-Abhängigkeiten konnten nicht importiert werden."
fi

echo ">>> Systemuser, Datenverzeichnis, Admin-Passwort ..."
if ! id -u alideals &>/dev/null; then
  useradd --system --home-dir "$DATA_DIR" --no-create-home --shell /usr/sbin/nologin alideals
fi
mkdir -p "$DATA_DIR"

# Bestehendes Passwort hat Vorrang; sonst übergebenes verwenden; sonst generieren.
if [[ -s "$PW_FILE" ]]; then
  ADMIN_PW=$(tr -d '\r\n' < "$PW_FILE")
elif [[ -n "$ADMIN_PASSWORD" ]]; then
  ADMIN_PW="$ADMIN_PASSWORD"
else
  ADMIN_PW=$(openssl rand -hex 10 2>/dev/null || date +%s%N | tail -c 13)
fi
[[ -n "$ADMIN_PW" ]] || die "Admin-Passwort konnte nicht ermittelt werden."
printf '%s\n' "$ADMIN_PW" > "$PW_FILE"
chmod 600 "$PW_FILE"

cat > "$ENV_FILE" <<ENVEOF
ALIDEALS_PORT=${PORT}
ALIDEALS_DATA_DIR=${DATA_DIR}
ALIDEALS_DB_PATH=${DB_FILE}
ALIDEALS_SECRET_KEY_PATH=${DATA_DIR}/secret.key
ALIDEALS_ADMIN_USER=admin
ALIDEALS_ADMIN_PASSWORD=${ADMIN_PW}
ALIDEALS_SCHEDULER_ENABLED=1
ALIDEALS_EXTENSION_DIR=${APP_DIR}/extension
PYTHONUNBUFFERED=1
PYTHONDONTWRITEBYTECODE=1
ENVEOF

# Bei bestehender DB das Admin-Passwort an die Passwortdatei angleichen.
if [[ -f "$DB_FILE" ]]; then
  ALIDEALS_DB_PATH="$DB_FILE" ALIDEALS_APP_PASSWORD="$ADMIN_PW" PYTHONPATH="$APP_DIR/backend" \
    "$APP_DIR/.venv/bin/python" - <<'PY' || die "Admin-Passwort konnte in der Datenbank nicht gesetzt werden."
import os
import sqlite3
from alideals.auth import change_admin_password, hash_password
from alideals.db import now_iso

path = os.environ["ALIDEALS_DB_PATH"]
password = os.environ["ALIDEALS_APP_PASSWORD"]
conn = sqlite3.connect(path)
try:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    row = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO users(username, password_hash, created_at) VALUES('admin', ?, ?)",
            (hash_password(password), now_iso()),
        )
    else:
        change_admin_password(conn, "admin", password)
    conn.commit()
finally:
    conn.close()
PY
fi

APP_VER=$(cd "$APP_DIR/backend" && "$APP_DIR/.venv/bin/python" -c 'import alideals; print(alideals.__version__)' 2>/dev/null || echo "1.0.0")
echo "$APP_VER" > "$APP_DIR/.version"

echo ">>> Berechtigungen setzen ..."
chown -R root:root "$APP_DIR/backend" "$APP_DIR/extension"
chmod -R a+rX "$APP_DIR/backend" "$APP_DIR/extension"
chown root:alideals "$ENV_FILE"
chmod 640 "$ENV_FILE"
chown -R alideals:alideals "$DATA_DIR"
chmod 750 "$DATA_DIR"
chmod -R a+rX "$APP_DIR/.venv" 2>/dev/null || true

echo ">>> Service aktivieren + starten ..."
systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
systemctl restart "$SERVICE_NAME"

echo ">>> Healthcheck im Container (Port ${PORT}) ..."
PORT_OK=""
for _ in $(seq 1 120); do
  if curl -fsS -o /dev/null --max-time 2 "http://127.0.0.1:${PORT}/health" 2>/dev/null; then
    PORT_OK=1
    break
  fi
  sleep 1
done
if [[ -z "$PORT_OK" ]]; then
  die "alideals lauscht nach Start nicht auf Port ${PORT}. Debug: journalctl -u alideals -e && ss -tlnp | grep ${PORT}"
fi
echo ">>> Healthcheck OK (HTTP 200 auf /health)."

rm -rf /tmp/alideals-src /tmp/alideals.tar.gz
echo ">>> Setup abgeschlossen."
INNEREOF
}

run_inner_setup() {
  CURRENT_STAGE="App-Installation"
  local ct_id="$1" host_dns="" admin_pw="${2:-}"
  header "⚙️  Installiere AliDeals im Container ${ct_id}"
  host_dns=$(grep -h '^nameserver' /etc/resolv.conf 2>/dev/null \
             | awk '{print $2}' | grep -v '^127\.' | head -n1 || true)
  if [[ -z "$host_dns" ]]; then host_dns="1.1.1.1"; fi
  write_inner_script
  pct push "$ct_id" "$TMP_DIR/setup-inner.sh" /root/setup-inner.sh
  # Variablen via env, kein Expansion-Heredoc. pipefail: Crash im Inner darf nicht von tee maskiert werden.
  pct exec "$ct_id" -- env PORT="$APP_PORT" HOST_DNS="$host_dns" \
      SOURCE_TARBALL_URL="$SOURCE_TARBALL_URL" TZ_NAME="$TZ_NAME" \
      ADMIN_PASSWORD="$admin_pw" \
      bash -c 'set -o pipefail; bash /root/setup-inner.sh 2>&1 | tee /var/log/alideals-setup.log'
}

get_installed_version() {
  local v=""
  v=$(pct exec "$1" -- sh -c 'cat /opt/alideals/.version 2>/dev/null' 2>/dev/null \
      | tr -d '[:space:]' || true)
  if [[ -n "$v" ]]; then echo "$v"; fi
}

# ── Verifikation ───────────────────────────────────────────────────────────
verify_installation() {
  CURRENT_STAGE="Verifikation"
  local ct_id="$1" tries=0 code="" ct_ip="" host_code="" diag=""

  header "✅ Verifikation"

  while true; do
    if pct exec "$ct_id" -- systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
      ok "Service ${SERVICE_NAME} läuft (Web/API auf Port ${APP_PORT})"
      break
    fi
    tries=$((tries + 1))
    if (( tries >= 120 )); then
      diag=$(pct exec "$ct_id" -- sh -c "journalctl -u ${SERVICE_NAME} -n 30 --no-pager 2>/dev/null || true" 2>/dev/null || true)
      die "Service ${SERVICE_NAME} läuft nicht.
${diag}
  Debug: pct exec ${ct_id} -- journalctl -u ${SERVICE_NAME} -e"
    fi
    sleep 1
  done

  if pct exec "$ct_id" -- test -f /opt/alideals/backend/alideals/static/index.html 2>/dev/null; then
    ok "Frontend vorhanden (/opt/alideals/backend/alideals/static/index.html)"
  else
    die "Frontend fehlt im Container – Tarball unvollständig?"
  fi

  if pct exec "$ct_id" -- test -f /opt/alideals/extension/manifest.json 2>/dev/null; then
    ok "Chrome-Erweiterung vorhanden (/opt/alideals/extension)"
  else
    warn "Chrome-Erweiterung fehlt unter /opt/alideals/extension (Extension-Download nicht verfügbar)."
  fi

  tries=0
  while true; do
    code=$(pct exec "$ct_id" -- curl -s -o /dev/null --max-time 3 -w '%{http_code}' \
           "http://127.0.0.1:${APP_PORT}${HEALTH_PATH}" 2>/dev/null || true)
    if [[ "$code" == "200" ]]; then
      ok "Web-UI/API antwortet im Container (HTTP 200 auf ${HEALTH_PATH})"
      break
    fi
    tries=$((tries + 1))
    if (( tries >= 120 )); then
      diag=$(pct exec "$ct_id" -- sh -c "
          echo '--- Listener auf Port ${APP_PORT} (ss -tlnp) ---'
          ss -tlnp 2>/dev/null | grep -E '[:.]${APP_PORT}' || echo '  (KEIN Listener auf Port ${APP_PORT})'
          echo '--- journalctl -u ${SERVICE_NAME} (letzte Zeilen) ---'
          journalctl -u ${SERVICE_NAME} --no-pager 2>/dev/null | tail -n 12 || true" 2>/dev/null || true)
      die "Web-UI/API antwortet nicht (letzter HTTP-Code: ${code:-unbekannt}) auf Port ${APP_PORT}.

${diag}
  Debug: pct exec ${ct_id} -- journalctl -u ${SERVICE_NAME} -e"
    fi
    sleep 1
  done

  ct_ip=$(get_ct_ip "$ct_id")
  if [[ -n "$ct_ip" ]]; then
    host_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
                "http://${ct_ip}:${APP_PORT}${HEALTH_PATH}" || true)
    if [[ "$host_code" == "200" ]]; then
      ok "Vom Host erreichbar: http://${ct_ip}:${APP_PORT} (HTTP 200)"
    else
      warn "Im Container OK, aber vom Proxmox-Host nicht erreichbar (HTTP ${host_code:-000} über http://${ct_ip}:${APP_PORT})."
      info "Prüfe CT-Firewall/Bridge: pct config ${ct_id} | grep -E 'net0|firewall'"
    fi
  fi
}

# ── Zusammenfassung ────────────────────────────────────────────────────────
print_summary() {
  header "🎯 AliDeals ist bereit!"

  local ct_ip="" installed_version="" storage_info="" admin_pw=""
  ct_ip=$(get_ct_ip "$CT_ID")
  if [[ -z "$ct_ip" ]]; then ct_ip="<IP-ADRESSE>"; fi
  installed_version=$(get_installed_version "$CT_ID" || true)
  if [[ -z "$installed_version" ]]; then installed_version="1.0.0"; fi
  storage_info=$(pct config "$CT_ID" 2>/dev/null \
    | awk -F': ' '/^rootfs/ {split($2, a, ":"); print a[1]; exit}' || true)
  if [[ -z "$storage_info" ]]; then storage_info="$CT_STORAGE"; fi
  admin_pw=$(pct exec "$CT_ID" -- cat /root/alideals-admin-pass.txt 2>/dev/null \
             | tr -d '\r\n' || true)

  echo ""
  echo -e "  ${GN}${BOLD}════════════════════════════════════════════════════════════${CL}"
  echo -e "  ${GN}  🌐 Web-UI:       http://${ct_ip}:${APP_PORT}${CL}"
  echo -e "  ${GN}  🔌 API-Health:   http://${ct_ip}:${APP_PORT}${HEALTH_PATH}${CL}"
  echo -e "  ${GN}  🧩 Erweiterung:  http://${ct_ip}:${APP_PORT}/api/extension.zip${CL}"
  echo -e "  ${GN}  🐚 Terminal:     pct enter ${CT_ID}${CL}"
  if [[ -n "$CT_PASSWORD" ]]; then
    echo -e "  ${GN}  🔑 Root-PW:      ${CT_PASSWORD}${CL}"
  fi
  if [[ -n "$admin_pw" ]]; then
    echo -e "  ${GN}  👤 Admin-Login:  Benutzer: ${ADMIN_USER}${CL}"
    echo -e "  ${GN}  🔐 Admin-PW:     ${admin_pw}${CL}"
  else
    echo -e "  ${GN}  👤 Admin-Login:  Benutzer: ${ADMIN_USER} (Passwort unverändert)${CL}"
  fi
  echo -e "  ${GN}  📦 AliDeals:     v${installed_version} (${REPO_OWNER}/${REPO_NAME})${CL}"
  echo -e "  ${GN}  📊 Ressourcen:   ${CT_CORES} vCPU, ${CT_MEMORY} MB RAM, ${CT_ROOTFS} GB Disk (${storage_info})${CL}"
  echo -e "  ${GN}  📁 App:          ${INSTALL_DIR}${CL}"
  echo -e "  ${GN}  💾 Daten:        ${DATA_DIR} (im CT, bleibt bei --update)${CL}"
  echo -e "  ${GN}  🔧 Installer:    v${INSTALLER_VERSION}${CL}"
  echo -e "  ${GN}${BOLD}════════════════════════════════════════════════════════════${CL}"
  echo ""
  echo -e "  ${CY}Nächste Schritte:${CL}"
  echo "  1. http://${ct_ip}:${APP_PORT} öffnen und mit ${ADMIN_USER} / obigem Passwort anmelden"
  echo "  2. In Einstellungen → Browser-Erweiterung Capture-Token erzeugen und extension.zip laden"
  echo "  3. Optional: AliExpress-API-Zugang (App-Key/Secret) hinterlegen – nötig für automatische Deal-Suchen"
  echo "  4. Produkte per Erweiterung oder manuell erfassen, Warenkorb im Zoll-Optimierer bündeln, Cron-Jobs anlegen"
  echo ""
  echo -e "  ${CY}Wichtig:${CL} Zollwerte sind Schätzungen (Stand Deutschland Dez 2026, editierbar). Keine Zoll-/Steuerberatung."
  echo "  Ohne offiziellen API-Zugang funktionieren Capture, Zollrechner, Watchlist und manuelle Daten – keine automatischen Suchen."
  echo ""
  echo -e "  ${CY}Nützliche Befehle (exakt kopierbar):${CL}"
  echo "  Status:    ${ONE_LINER} -- --status"
  echo "  Update:    ${ONE_LINER} -- --update"
  echo "  Deinstall: ${ONE_LINER} -- --uninstall"
  echo "  Logs:      pct exec ${CT_ID} -- journalctl -u ${SERVICE_NAME} -f"
}

# ── Install ────────────────────────────────────────────────────────────────
do_install() {
  header "🎯 Installiere AliDeals (LXC)"
  info "Installer-Version: v${INSTALLER_VERSION}"
  require_root
  require_pct
  validate_args

  local existing="" admin_pw=""
  existing=$(find_ct_id_by_hostname || true)
  if [[ -n "$existing" ]]; then
    if [[ "$FORCE_RECREATE" == "true" ]]; then
      warn "Container ${existing} (${CT_HOSTNAME}) existiert – --force: wird vor der Neuinstallation gelöscht."
      EXISTING_CT_ID="$existing"
      if [[ -z "$CT_ID" ]]; then CT_ID="$existing"; fi
    else
      die "Container ${existing} mit Hostname '${CT_HOSTNAME}' existiert bereits.
  Update:         ${ONE_LINER} -- --update
  Neu aufsetzen:  ${ONE_LINER} -- --force"
    fi
  fi

  if [[ -z "$CT_ID" ]]; then
    CT_ID=$(find_free_id)
    info "Nächste freie CT-ID: ${CT_ID}"
  else
    if ! [[ "$CT_ID" =~ ^[0-9]{1,9}$ ]]; then
      die "Ungültige CT-ID '$CT_ID'."
    fi
    if id_in_use "$CT_ID"; then
      if [[ "$FORCE_RECREATE" == "true" && "$CT_ID" == "${EXISTING_CT_ID:-}" ]]; then
        :
      else
        die "CT-ID ${CT_ID} ist bereits belegt (CT oder VM). Bitte andere --id wählen."
      fi
    fi
  fi

  if [[ -z "$CT_PASSWORD" ]]; then
    CT_PASSWORD=$(openssl rand -base64 12 2>/dev/null | tr -d '/+=' | cut -c1-16 || true)
    if [[ -z "$CT_PASSWORD" ]]; then CT_PASSWORD="alideals-$(date +%s)"; fi
  fi
  admin_pw=$(openssl rand -hex 10 2>/dev/null || date +%s%N | tail -c 13)
  resolve_sshkey

  if [[ -n "$EXISTING_CT_ID" && "$FORCE_RECREATE" == "true" ]]; then
    if id_in_use "$EXISTING_CT_ID"; then
      warn "Lösche vorhandenen Container ${EXISTING_CT_ID} (--force) ..."
      pct stop "$EXISTING_CT_ID" >/dev/null 2>&1 || true
      pct destroy "$EXISTING_CT_ID" --purge || die "Vorhandener Container ${EXISTING_CT_ID} konnte nicht gelöscht werden."
    fi
  fi

  select_storage
  select_template
  create_container
  verify_ct_started "$CT_ID"
  wait_for_ct_ip "$CT_ID"
  verify_ct_dns "$CT_ID"
  run_inner_setup "$CT_ID" "$admin_pw"
  verify_installation "$CT_ID"
  print_summary
}

# ── Update ─────────────────────────────────────────────────────────────────
do_update() {
  CURRENT_STAGE="Update"
  header "🔄 Update AliDeals"
  require_root
  require_pct
  validate_args
  resolve_ct_id_or_die
  ensure_ct_running "$CT_ID"

  if [[ "$PORT_SET" != "true" ]]; then
    local detected=""
    detected=$(get_ct_port "$CT_ID")
    if [[ -n "$detected" ]]; then APP_PORT="$detected"; fi
  fi
  if ! [[ "$APP_PORT" =~ ^[0-9]+$ ]] || (( APP_PORT < 1024 || APP_PORT > 65535 )); then
    APP_PORT="8796"
  fi

  verify_ct_dns "$CT_ID"
  # Passwort wird im Inner aus /root/alideals-admin-pass.txt übernommen (bleibt erhalten).
  run_inner_setup "$CT_ID" ""
  verify_installation "$CT_ID"
  ok "Update abgeschlossen – Daten, Watchlist, Jobs und Einstellungen unter ${DATA_DIR} blieben erhalten."
  print_summary
}

# ── Uninstall ──────────────────────────────────────────────────────────────
do_uninstall() {
  CURRENT_STAGE="Deinstallation"
  header "🗑️  Deinstalliere AliDeals"
  require_root
  require_pct

  if [[ -n "$CT_ID" ]]; then
    if ! [[ "$CT_ID" =~ ^[0-9]+$ ]]; then
      die "CT-ID '${CT_ID}' ist nicht numerisch."
    fi
    if ! id_in_use "$CT_ID"; then
      warn "Container ${CT_ID} existiert nicht – nichts zu tun."
      return 0
    fi
  else
    CT_ID=$(find_ct_id_by_hostname || true)
    if [[ -z "$CT_ID" ]]; then
      warn "Kein Container mit Hostname '${CT_HOSTNAME}' gefunden – nichts zu tun."
      return 0
    fi
  fi

  warn "Container ${CT_ID} (${CT_HOSTNAME}) wird GESTOPPT und GELÖSCHT."
  warn "AliDeals-Daten, Einstellungen und Watchlist liegen im Container – sie gehen dabei verloren."
  if [[ "$ASSUME_YES" != "true" ]]; then
    local answer=""
    if ! read -r -t 60 -p "Wirklich löschen? (ja/NEIN): " answer; then
      die "Keine Bestätigung erhalten (nicht-interaktiv?) – nichts gelöscht.
  Erzwingen: ${ONE_LINER} -- --uninstall --yes"
    fi
    if [[ "${answer,,}" != "ja" && "${answer,,}" != "j" ]]; then
      info "Abgebrochen – nichts gelöscht."
      return 0
    fi
  fi

  pct stop "$CT_ID" >/dev/null 2>&1 || true
  if ! pct destroy "$CT_ID" --purge; then
    die "Container ${CT_ID} konnte nicht gelöscht werden."
  fi
  ok "Container ${CT_ID} gelöscht."
}

# ── Status ─────────────────────────────────────────────────────────────────
do_status() {
  CURRENT_STAGE="Status"
  header "📊 Status AliDeals"
  info "Installer-Version: v${INSTALLER_VERSION}"
  require_root
  require_pct

  local ct_id=""
  if [[ -n "$CT_ID" ]]; then
    if ! [[ "$CT_ID" =~ ^[0-9]+$ ]]; then
      die "CT-ID '${CT_ID}' ist nicht numerisch."
    fi
    if ! id_in_use "$CT_ID"; then
      warn "Container ${CT_ID} existiert nicht."
      return 0
    fi
    ct_id="$CT_ID"
  else
    ct_id=$(find_ct_id_by_hostname || true)
    if [[ -z "$ct_id" ]]; then
      warn "Kein Container mit Hostname '${CT_HOSTNAME}' gefunden."
      info "Installieren: ${ONE_LINER}"
      return 0
    fi
  fi
  CT_ID="$ct_id"

  local state=""
  state=$(pct status "$ct_id" 2>/dev/null | awk '{print $2}' || true)
  pct list 2>/dev/null | awk -v id="$ct_id" -v st="$state" -v hn="$CT_HOSTNAME" \
    '$1==id {print "Container:  " $1 " (" hn ") – " st}' || true

  if [[ "$state" != "running" ]]; then
    warn "Container ${ct_id} ist nicht gestartet (${state:-unbekannt}) – Service/Version/Web-UI ohne Start nicht prüfbar."
    info "Starten:    pct start ${ct_id}"
    return 0
  fi

  local port=""
  port=$(get_ct_port "$ct_id")
  if [[ -z "$port" ]]; then port="$APP_PORT"; fi

  if pct exec "$ct_id" -- systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
    ok "Service:    ${SERVICE_NAME} läuft (Port ${port})"
  else
    err "Service:    ${SERVICE_NAME} läuft NICHT"
    info "Logs:       pct exec ${ct_id} -- journalctl -u ${SERVICE_NAME} -e"
  fi

  local installed_version=""
  installed_version=$(get_installed_version "$ct_id" || true)
  if [[ -n "$installed_version" ]]; then
    info "Version:    AliDeals v${installed_version}"
  else
    warn "Version:    nicht ermittelbar (App installiert?)"
  fi

  local ct_ip=""
  ct_ip=$(get_ct_ip "$ct_id")
  if [[ -n "$ct_ip" ]]; then
    local code=""
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://${ct_ip}:${port}${HEALTH_PATH}" || true)
    if [[ "$code" == "200" ]]; then
      ok "Web-UI:     http://${ct_ip}:${port}  (HTTP ${code})"
    else
      warn "Web-UI:     http://${ct_ip}:${port}  (HTTP ${code:-000} – nicht erreichbar)"
    fi
  fi

  local data_info=""
  data_info=$(pct exec "$ct_id" -- sh -c 'du -sh /var/lib/alideals 2>/dev/null | awk "{print \$1}"' 2>/dev/null | tr -d '[:space:]' || true)
  if [[ -n "$data_info" ]]; then
    info "Daten:      ${DATA_DIR} (${data_info})"
  fi
}

# ── Main ────────────────────────────────────────────────────────────────────
parse_args "$@"

if [[ "$UPDATE" == "true" && "$UNINSTALL" == "true" ]]; then
  die "--update und --uninstall können nicht kombiniert werden."
fi

if [[ "$STATUS_CHECK" == "true" ]]; then
  do_status
elif [[ "$UNINSTALL" == "true" ]]; then
  do_uninstall
elif [[ "$UPDATE" == "true" ]]; then
  do_update
else
  do_install
fi
