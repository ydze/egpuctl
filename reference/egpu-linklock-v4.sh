#!/usr/bin/env bash
# egpu-linklock - keeps an NVIDIA eGPU on USB4 / Thunderbolt stable on an AMD laptop by locking
# its PCIe link speed before the NVIDIA driver loads.
#
# Why: the GPU normally lowers its PCIe link speed when idle and raises it when rendering
# starts. On this laptop (Ryzen AI 9 HX 370 + Thunderbolt 5 eGPU box) that speed change makes
# the platform hard-reset. With the speed locked and autonomous speed changes off, it never
# happens.
#
# "run" does this BEFORE the NVIDIA driver is loaded:
#   1. keeps every port on the eGPU path out of runtime suspend
#   2. turns off ASPM and L1 substates on the eGPU's PCIe links
#   3. locks the GPU link to one PCIe speed and disables autonomous speed changes
#      (Link Control 2), retrains it, and checks the GPU still answers
#   4. loads the driver with runtime D3 off, then re-checks that nothing was undone
#   5. optionally limits clocks/power ("low") or pins the GPU in P0 ("p0")
#
# Commands:
#   sudo bash egpu-linklock.sh install [GEN]  make the fix permanent (GEN defaults to 4)
#   sudo egpu-linklock status                 show the link state and the automatic setup
#   sudo egpu-linklock uninstall              remove everything again (the resets come back!)
#   sudo egpu-linklock run GEN CLOCKS         lock the link and load the driver by hand
#   sudo egpu-linklock prepare                only block automatic driver loading (manual mode)
#
# "install" sets up:
#   /etc/modprobe.d/egpu-linklock.conf        stops anything else from loading the NVIDIA driver
#   kernel parameters in /etc/default/grub    boot blacklist for the driver, USB4 CLx states off
#   /usr/local/sbin/egpu-linklock             this script
#   /etc/udev/rules.d/99-egpu-linklock.rules  starts the service when the eGPU appears
#   /etc/systemd/system/egpu-linklock.service runs "egpu-linklock run GEN none"
#
# Optional environment: EGPU_GPU=0000:03:00.0 picks the GPU if several NVIDIA GPUs exist.

set -uo pipefail

SYSFS="${EGPU_SYSFS:-/sys}"                                    # the EGPU_* path overrides
PROCFS="${EGPU_PROC:-/proc}"                                   # exist for testing only
GRUB_FILE="${EGPU_GRUB_FILE:-/etc/default/grub}"
GRUB_CFG="${EGPU_GRUB_CFG:-/boot/grub/grub.cfg}"
MODCONF="${EGPU_MODCONF:-/etc/modprobe.d/egpu-linklock.conf}"
INSTALL_BIN="${EGPU_BIN:-/usr/local/sbin/egpu-linklock}"
UNIT_FILE="${EGPU_UNIT:-/etc/systemd/system/egpu-linklock.service}"
RULE_FILE="${EGPU_RULE:-/etc/udev/rules.d/99-egpu-linklock.rules}"
UNIT_NAME="egpu-linklock.service"
PARAMS="modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"
NV_MODULES=(nvidia nvidia_modeset nvidia_drm nvidia_uvm)   # load order
TAG="egpu-linklock"
BDF_RE='^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$'
ME="$(basename "$0")"
SELF="$(readlink -f "$0" 2>/dev/null || printf '%s' "$0")"
if [[ $SELF == "$(readlink -f "$INSTALL_BIN" 2>/dev/null)" ]]; then CMD="sudo egpu-linklock"; else CMD="sudo bash $ME"; fi
SERVICE=0; [[ -n ${INVOCATION_ID:-} ]] && SERVICE=1   # started by systemd: output goes to the journal

MODCONF_TEXT="# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock uninstall\".
# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load
# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"
# loads the driver on purpose with \"modprobe --ignore-install\".
install nvidia /bin/false
install nvidia_modeset /bin/false
install nvidia_drm /bin/false
install nvidia_uvm /bin/false"

RULE_TEXT="# Written by \"egpu-linklock install\"; removed by \"egpu-linklock uninstall\".
# When an NVIDIA GPU appears on the PCI bus (the eGPU, at boot or when plugged in), start
# $UNIT_NAME, which locks its PCIe link speed and then loads the NVIDIA driver.
ACTION==\"add\", SUBSYSTEM==\"pci\", ATTR{vendor}==\"0x10de\", ATTR{class}==\"0x03*\", TAG+=\"systemd\", ENV{SYSTEMD_WANTS}+=\"$UNIT_NAME\""

unit_text() {   # unit_text GEN
  cat <<EOF
# Written by "egpu-linklock install"; removed by "egpu-linklock uninstall".
# Started by $RULE_FILE when the eGPU appears (at boot or when plugged in).
[Unit]
Description=Lock the eGPU PCIe link speed, then load the NVIDIA driver
ConditionPathExists=$MODCONF
# When the box is connected at boot, finish before the boot splash ends and the login
# screen starts, so no compositor is starting up while the NVIDIA driver is loading.
Before=plymouth-quit.service display-manager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$INSTALL_BIN run $1 none
SyslogIdentifier=$TAG
TimeoutStartSec=60
EOF
}

# Software that manages NVIDIA laptop GPUs and fights over the eGPU
warn_conflicts() {
  if systemctl is-enabled supergfxd.service >/dev/null 2>&1 || systemctl is-active supergfxd.service >/dev/null 2>&1; then
    warn "supergfxd (ASUS GPU switching) is enabled. It treats the eGPU as a built-in laptop GPU:"
    warn "it tries to load the driver, changes its power management and starts nvidia-powerd."
    warn "Turn it off with:  sudo systemctl disable --now supergfxd"
  fi
}

# ---------------------------------------------------------------- output / logging
# Manual runs print to the terminal and also log with logger (so a reset leaves a trace).
# Service runs only print: systemd puts that in the journal, "<4>" / "<3>" mark warnings / errors.
flush_logs() { journalctl --sync >/dev/null 2>&1 || true; sync; }
syslog() { (( SERVICE )) || logger -t "$TAG" "$@" 2>/dev/null || true; }
log()  { printf '  %s\n' "$*"; syslog -- "$*"; }
step() { if (( SERVICE )); then printf '== %s\n' "$*"; else printf '\n== %s\n' "$*"; fi; syslog -- "== $*"; }
warn() {
  if (( SERVICE )); then printf '<4>[!] %s\n' "$*" >&2; else printf '  [!] %s\n' "$*" >&2; fi
  syslog -p user.warning -- "WARN: $*"
}
die()  {
  if (( SERVICE )); then printf '<3>[X] %s\n' "$*" >&2; else printf '\n[X] %s\n' "$*" >&2; fi
  syslog -p user.err -- "FAIL: $*"
  flush_logs
  exit 1
}

usage() {
  cat <<EOF
Usage:
  $CMD install [GEN]     make the fix permanent: whenever the eGPU appears (at boot or
                           when plugged in), lock its link at Gen GEN (default 4), then
                           load the NVIDIA driver. Reboot afterwards.
  $CMD status            show the link state and whether the automatic setup ran
  $CMD uninstall         remove everything again (the resets come back without the lock!)
  $CMD run GEN CLOCKS    lock the link and load the driver by hand
                           GEN    = 1, 2, 3 or 4  (PCIe generation for the GPU link)
                           CLOCKS = low  (clocks 210-1000 MHz + minimum power limit)
                                    p0   (GPU pinned at high clocks, no P-state changes)
                                    none (driver defaults)
  $CMD prepare           only block automatic driver loading (manual mode), then reboot
EOF
}

# ---------------------------------------------------------------- PCI register helpers
# rd DEV REG  -> register value as plain hex (non-zero exit if unreadable)
rd() {
  local v
  v=$(setpci -s "$1" "$2" 2>/dev/null) || return 1
  [[ $v =~ ^[0-9a-fA-F]+$ ]] || return 1
  printf '%s' "$v"
}
# rdi DEV REG -> register value as a decimal integer
rdi() {
  local v
  v=$(rd "$1" "$2") || return 1
  printf '%d' "$((16#$v))"
}
# wr DEV REG=VALUE[:MASK] -> hex values; only the bits set in MASK are changed
wr() {
  local out
  if ! out=$(setpci -s "$1" "$2" 2>&1); then
    warn "setpci -s $1 $2 failed: $out"
    return 1
  fi
}

dev_path()  { printf '%s/bus/pci/devices/%s' "$SYSFS" "$1"; }
funcs_of()  { local f; for f in "$SYSFS"/bus/pci/devices/"${1%.*}".*; do [[ -e $f ]] && printf '%s\n' "${f##*/}"; done; }
port_type() { local v; v=$(rdi "$1" CAP_EXP+02.w) || return 1; printf '%d' $(( (v >> 4) & 0xf )); }
max_gen()   { local v; v=$(rdi "$1" CAP_EXP+0c.l) || { printf '0'; return 1; }; printf '%d' $(( v & 0xf )); }
cur_gen()   { local v; v=$(rdi "$1" CAP_EXP+12.w) || { printf '0'; return 1; }; printf '%d' $(( v & 0xf )); }

type_name() {
  case "$1" in
    0) echo "endpoint" ;; 1) echo "legacy endpoint" ;; 4) echo "root port" ;;
    5) echo "switch upstream port" ;; 6) echo "switch downstream port" ;; *) echo "port type $1" ;;
  esac
}
gen_name() {
  case "$1" in
    1) echo "2.5GT/s (Gen1)" ;; 2) echo "5GT/s (Gen2)" ;; 3) echo "8GT/s (Gen3)" ;;
    4) echo "16GT/s (Gen4)" ;; 5) echo "32GT/s (Gen5)" ;; *) echo "unknown ($1)" ;;
  esac
}
link_line() {
  local s
  s=$(rdi "$1" CAP_EXP+12.w) || { echo "unreadable"; return; }
  printf '%s x%d' "$(gen_name $(( s & 0xf )))" $(( (s >> 4) & 0x3f ))
}
lnkctl2_line() {
  local v auto="on"
  v=$(rdi "$1" CAP_EXP+30.w) || { echo "LnkCtl2 unreadable"; return; }
  (( (v >> 5) & 1 )) && auto="OFF"
  printf 'target %s, autonomous speed changes %s' "$(gen_name $(( v & 0xf )))" "$auto"
}
aspm_line() {
  local v
  v=$(rdi "$1" CAP_EXP+10.w) || { echo "ASPM ?"; return; }
  case $(( v & 3 )) in 0) echo "ASPM off" ;; 1) echo "ASPM L0s" ;; 2) echo "ASPM L1" ;; 3) echo "ASPM L0s+L1" ;; esac
}
l1ss_line() {
  local v
  v=$(rdi "$1" ECAP_L1PM+04.l) || { echo "no L1 substates"; return; }
  if (( (v & 0xf) == 0 )); then echo "L1 substates off"; else printf 'L1 substates ON (0x%x)' $(( v & 0xf )); fi
}

# ---------------------------------------------------------------- driver-autoload blocks
cmdline_active() { grep -qF "modprobe.blacklist=nvidia" "$PROCFS/cmdline" 2>/dev/null; }
modconf_active() { [[ -f $MODCONF ]] && grep -q '^install nvidia /bin/false' "$MODCONF"; }
driver_loaded()  { [[ -d $SYSFS/module/nvidia ]]; }
auto_installed() { [[ -f $UNIT_FILE && -f $RULE_FILE ]]; }

# Seconds after boot at which the NVIDIA kernel module announced itself (empty if unknown)
driver_load_time() {
  dmesg 2>/dev/null | grep -m1 -E 'NVRM: loading NVIDIA' | sed -nE 's/^\[ *([0-9]+)\.[0-9]+\].*/\1/p'
}

explain_loaded() {
  local t when=""
  t=$(driver_load_time)
  [[ -n $t ]] && when=" (it was loaded ${t} s after boot)"
  if ! modconf_active; then
    die "The NVIDIA driver is already loaded${when}.
    The boot blacklist only stops automatic loading. Apps that use the NVIDIA libraries load
    the driver through NVIDIA's helper (nvidia-modprobe), and that ignores the blacklist.
    Fix: run '$CMD install' (or 'prepare'), which blocks that too, then reboot."
  elif ! cmdline_active; then
    die "The NVIDIA driver is already loaded${when}.
    The boot parameters are not active in this boot (they are missing from /proc/cmdline).
    Check that 'update-grub' finished without errors ('$CMD install' runs it again),
    then reboot."
  else
    die "The NVIDIA driver is already loaded${when}, so the link can't be changed safely.
    If you already set up the eGPU in this boot, there is nothing to do: '$CMD status'
    shows the state. Otherwise send the output of:
        journalctl -b -o short-monotonic | grep -m8 -iE 'nvidia|NVRM|egpu-linklock'"
  fi
}

# load_mod NAME [PARAM=VALUE...] -> loads the module even though automatic loading is blocked
load_mod() {
  local name=$1 out
  out=$(modprobe --ignore-install "$@" 2>&1) || true
  [[ -d $SYSFS/module/$name ]] && return 0
  [[ -n $out ]] && warn "$out"
  return 1
}

update_grub_cfg() {
  if command -v update-grub >/dev/null; then
    update-grub
  elif command -v grub-mkconfig >/dev/null; then
    grub-mkconfig -o "$GRUB_CFG"
  else
    die "Neither update-grub nor grub-mkconfig found"
  fi
}

apply_blocks() {   # the modprobe.d block and the kernel parameters (both idempotent)
  [[ -f $GRUB_FILE ]] || die "$GRUB_FILE not found"
  if [[ -f $MODCONF && "$(<"$MODCONF")" == "$MODCONF_TEXT" ]]; then
    log "Block for apps / nvidia-modprobe: already in place ($MODCONF)"
  else
    mkdir -p "$(dirname "$MODCONF")" || die "Could not create $(dirname "$MODCONF")"
    printf '%s\n' "$MODCONF_TEXT" > "$MODCONF" || die "Could not write $MODCONF"
    log "Created $MODCONF"
  fi
  if grep -qF -- "$PARAMS" "$GRUB_FILE"; then
    log "Boot parameters: already in $GRUB_FILE"
  else
    grep -qE "^GRUB_CMDLINE_LINUX_DEFAULT=[\"']" "$GRUB_FILE" || die "No GRUB_CMDLINE_LINUX_DEFAULT line in $GRUB_FILE"
    cp -a "$GRUB_FILE" "$GRUB_FILE.egpu-backup" || die "Could not back up $GRUB_FILE"
    sed -i -E "s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\\1$PARAMS /" "$GRUB_FILE" || die "Editing $GRUB_FILE failed"
    grep -qF -- "$PARAMS" "$GRUB_FILE" || die "Editing $GRUB_FILE failed; the original is at $GRUB_FILE.egpu-backup"
    log "Added to the kernel command line: $PARAMS"
    log "Backup of the old file: $GRUB_FILE.egpu-backup"
  fi
  if [[ -r $GRUB_CFG ]] && grep -qF -- "$PARAMS" "$GRUB_CFG"; then
    log "GRUB menu already up to date"
  else
    update_grub_cfg || die "Updating GRUB failed"
  fi
}

remove_blocks() {
  if [[ -f $MODCONF ]]; then
    rm -f "$MODCONF" || die "Could not remove $MODCONF"
    log "Removed $MODCONF"
  else
    log "$MODCONF is not there; nothing to remove"
  fi
  [[ -f $GRUB_FILE ]] || die "$GRUB_FILE not found"
  if grep -qF -- "$PARAMS" "$GRUB_FILE"; then
    local tmp
    tmp=$(mktemp) || die "mktemp failed"
    awk -v p="$PARAMS" '{
        i = index($0, p " ")
        if (i) { $0 = substr($0, 1, i - 1) substr($0, i + length(p) + 1) }
        else { i = index($0, p); if (i) $0 = substr($0, 1, i - 1) substr($0, i + length(p)) }
        print
      }' "$GRUB_FILE" > "$tmp" || { rm -f "$tmp"; die "Editing $GRUB_FILE failed"; }
    cat "$tmp" > "$GRUB_FILE"
    rm -f "$tmp"
    log "Removed from the kernel command line: $PARAMS"
  else
    log "The boot parameters are not in $GRUB_FILE; nothing to remove"
  fi
  update_grub_cfg || die "Updating GRUB failed"
}

# ---------------------------------------------------------------- discovery
GPU=""; DSP=""; GPU_FUNCS=(); CHAIN=()   # CHAIN = GPU, its port, ... up to the root port

discover() {
  local d vendor class
  local -a found=()
  if [[ -n ${EGPU_GPU:-} ]]; then
    found=("$EGPU_GPU")
  else
    for d in "$SYSFS"/bus/pci/devices/*; do
      [[ -r $d/vendor && -r $d/class ]] || continue
      vendor=$(<"$d/vendor"); class=$(<"$d/class")
      [[ $vendor == 0x10de ]] || continue
      [[ $class == 0x0300* || $class == 0x0302* ]] || continue
      found+=("${d##*/}")
    done
  fi
  (( ${#found[@]} > 0 )) || die "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)"
  (( ${#found[@]} == 1 )) || die "Several NVIDIA GPUs found (${found[*]}). Choose one: sudo EGPU_GPU=<address> ..."
  GPU=${found[0]}
  [[ $GPU =~ $BDF_RE && -e $(dev_path "$GPU") ]] || die "GPU address '$GPU' not found"
  mapfile -t GPU_FUNCS < <(funcs_of "$GPU")

  local p name
  p=$(readlink -f "$(dev_path "$GPU")") || die "Cannot resolve the sysfs path of $GPU"
  CHAIN=()
  while :; do
    name=${p##*/}
    [[ $name =~ $BDF_RE ]] || break
    CHAIN+=("$name")
    p=${p%/*}
  done
  (( ${#CHAIN[@]} >= 2 )) || die "Could not find the PCIe port above $GPU"
  DSP=${CHAIN[1]}
}

check_alive() {   # GPU answers config reads and the port above reports an active link
  local vid cap sta
  vid=$(rd "$GPU" VENDOR_ID.w) || return 1
  [[ ${vid,,} == 10de ]] || return 1
  cap=$(rdi "$DSP" CAP_EXP+0c.l) || return 1
  if (( (cap >> 20) & 1 )); then            # port supports "Data Link Layer Link Active" reporting
    sta=$(rdi "$DSP" CAP_EXP+12.w) || return 1
    (( (sta >> 13) & 1 )) || return 1
  fi
  return 0
}

show_state() {
  local dev
  log "GPU link now: $(link_line "$GPU")   (GPU max $(gen_name "$(max_gen "$GPU")"), port max $(gen_name "$(max_gen "$DSP")"))"
  for dev in "$DSP" "$GPU"; do
    log "$dev: $(lnkctl2_line "$dev"); $(aspm_line "$dev"); $(l1ss_line "$dev")"
  done
}

keep_awake() {
  local dev pc ps s
  for dev in "${CHAIN[@]}" "${GPU_FUNCS[@]}"; do
    pc="$(dev_path "$dev")/power/control"
    if [[ -w $pc ]]; then
      echo on > "$pc" 2>/dev/null || warn "Could not disable runtime suspend on $dev"
    fi
  done
  for dev in "${CHAIN[@]}"; do
    ps="$(dev_path "$dev")/power_state"
    if [[ -r $ps ]]; then
      s=$(<"$ps")
      [[ $s == D0 ]] || warn "$dev is in power state $s (expected D0)"
    fi
  done
}

# ASPM off on one link: downstream side first, then the port (order from the PCIe spec),
# then the L1 PM substate enables in the same order. Only the enable bits are touched.
aspm_off_link() {
  local parent=$1 child=$2 f
  local -a kids
  mapfile -t kids < <(funcs_of "$child")
  for f in "${kids[@]}"; do wr "$f" CAP_EXP+10.w=0000:0003 || true; done
  wr "$parent" CAP_EXP+10.w=0000:0003 || true
  for f in "${kids[@]}" "$parent"; do
    if rd "$f" ECAP_L1PM+04.l >/dev/null; then
      wr "$f" ECAP_L1PM+04.l=00000000:0000000f || true
    fi
  done
}

each_link() {   # each_link FUNCTION -> calls FUNCTION PARENT CHILD for every real link on the path
  local i parent child pt
  for (( i = 0; i + 1 < ${#CHAIN[@]}; i++ )); do
    child=${CHAIN[i]}; parent=${CHAIN[i+1]}
    pt=$(port_type "$parent") || continue
    [[ $pt == 4 || $pt == 6 ]] || continue   # a link exists below root ports and downstream ports only
    "$1" "$parent" "$child"
  done
}
report_link() { log "link $1 -> $2: port $(aspm_line "$1"), device $(aspm_line "$2"), $(l1ss_line "$2")"; }

wait_training() {
  local i v
  for (( i = 0; i < 40; i++ )); do
    v=$(rdi "$DSP" CAP_EXP+12.w) || return 1
    (( (v & 0x0800) == 0 )) && return 0
    sleep 0.1
  done
  return 1
}

set_clocks() {
  local mode=$1 pl mg mm lo
  if ! command -v nvidia-smi >/dev/null; then warn "nvidia-smi not found; clocks untouched"; return; fi
  nvidia-smi -pm 1 >/dev/null 2>&1 || warn "Could not enable persistence mode"
  case $mode in
    low)
      if nvidia-smi -lgc 210,1000 >/dev/null 2>&1; then log "GPU clocks limited to 210-1000 MHz"; else warn "Could not limit GPU clocks"; fi
      pl=$(nvidia-smi --query-gpu=power.min_limit --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ')
      if [[ $pl =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
        pl=$(awk -v x="$pl" 'BEGIN { printf "%d", (x == int(x)) ? x : int(x) + 1 }')
        if nvidia-smi -pl "$pl" >/dev/null 2>&1; then log "Power limit set to the minimum, $pl W"; else warn "Could not lower the power limit"; fi
      else
        warn "Could not read the minimum power limit"
      fi ;;
    p0)
      mg=$(nvidia-smi --query-gpu=clocks.max.graphics --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ')
      mm=$(nvidia-smi --query-gpu=clocks.max.memory --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ')
      if [[ $mg =~ ^[0-9]+$ && $mm =~ ^[0-9]+$ ]]; then
        lo=$(( mg < 2000 ? mg : 2000 ))
        if nvidia-smi -lgc "$lo,$mg" >/dev/null 2>&1; then log "GPU clocks pinned to $lo-$mg MHz"; else warn "Could not pin GPU clocks"; fi
        if nvidia-smi -lmc "$mm,$mm" >/dev/null 2>&1; then log "Memory clock pinned to $mm MHz"; else warn "Could not pin the memory clock"; fi
      else
        warn "Could not read the maximum clocks; P0 pinning skipped"
      fi ;;
    none) log "Clocks and power left at driver defaults" ;;
  esac
}

preflight() {
  [[ $EUID -eq 0 ]] || die "Please run with sudo."
  command -v setpci >/dev/null || die "setpci not found (package: pciutils)"
  local ld="$SYSFS/kernel/security/lockdown"
  if [[ -r $ld ]] && grep -qE '\[(integrity|confidentiality)\]' "$ld"; then
    die "Kernel lockdown is on (usually because of Secure Boot), which blocks PCI register writes."
  fi
}

# ---------------------------------------------------------------- commands
cmd_run() {
  local gen=${1:-} clocks=${2:-} pt cur v want dev drv clx m
  [[ $gen =~ ^[1-4]$ ]] || { usage; die "GEN must be 1, 2, 3 or 4"; }
  [[ $clocks =~ ^(low|p0|none)$ ]] || { usage; die "CLOCKS must be low, p0 or none"; }
  preflight
  udevadm settle --timeout=10 >/dev/null 2>&1 || true   # let a freshly plugged-in box finish appearing

  step "Checks"
  driver_loaded && explain_loaded
  discover
  if [[ -L $(dev_path "$GPU")/driver ]]; then
    drv=$(basename "$(readlink -f "$(dev_path "$GPU")/driver")")
    die "The GPU is already bound to the '$drv' driver. Run '$CMD install', reboot, then try again."
  fi
  pt=$(port_type "$DSP") || die "Cannot read the PCIe capability of $DSP"
  [[ $pt == 6 || -n ${EGPU_FORCE:-} ]] || die "$DSP above the GPU is a $(type_name "$pt"), not an eGPU switch port. Stopping."
  clx=$(cat "$SYSFS/module/thunderbolt/parameters/clx" 2>/dev/null || true)
  [[ $clx == Y ]] && warn "USB4 low-power states (CLx) are still enabled; '$CMD install' + reboot turns them off"
  modconf_active || warn "Driver autoload is not fully blocked; run '$CMD install' and reboot"
  log "GPU $GPU (functions: ${GPU_FUNCS[*]})"
  log "Path from GPU to the laptop: ${CHAIN[*]}"
  (( gen <= $(max_gen "$DSP") && gen <= $(max_gen "$GPU") )) || die "Gen$gen is above what this link supports"

  step "Before"
  show_state

  step "1/5 Keeping the eGPU path awake (no runtime suspend)"
  keep_awake

  step "2/5 Turning off ASPM and L1 substates on the eGPU links"
  each_link aspm_off_link
  each_link report_link

  step "3/5 Locking the GPU link to $(gen_name "$gen")"
  want=$(( 0x20 | gen ))               # bit 5 = hardware autonomous speed disable, bits 3:0 = target
  wr "$DSP" "CAP_EXP+30.w=$(printf '%04x' "$want"):002f" || die "Could not write Link Control 2 on $DSP"
  wr "$GPU" "CAP_EXP+30.w=$(printf '%04x' "$want"):002f" || die "Could not write Link Control 2 on $GPU"
  wait_training || warn "Link was still training before the retrain"
  wr "$DSP" CAP_EXP+10.w=0020:0020 || die "Could not trigger link retraining on $DSP"
  sleep 0.1
  wait_training || warn "Link did not report training finished within 4 s"
  sleep 0.3
  check_alive || die "The GPU did not come back after retraining. The driver was NOT loaded. Reboot (box connected) before trying again."
  cur=$(cur_gen "$GPU")
  (( cur <= gen )) || die "The link is at $(gen_name "$cur"); the lock did not take. The driver was NOT loaded."
  (( cur == gen )) || warn "The link trained at $(gen_name "$cur"), below the requested $(gen_name "$gen")"
  show_state

  step "4/5 Loading the NVIDIA driver with runtime D3 off"
  flush_logs
  load_mod nvidia NVreg_DynamicPowerManagement=0x00 || die "Loading the nvidia module failed (see: sudo dmesg | tail -n 40)"
  for m in "${NV_MODULES[@]:1}"; do
    load_mod "$m" || warn "Loading $m failed"
  done
  udevadm settle --timeout=30 >/dev/null 2>&1 || true
  sleep 2
  keep_awake
  for dev in "$DSP" "$GPU"; do
    v=$(rdi "$dev" CAP_EXP+30.w) || { warn "Cannot read Link Control 2 of $dev"; continue; }
    if (( (v & 0x2f) != want )); then
      warn "The driver changed Link Control 2 on $dev; restoring the lock"
      wr "$dev" "CAP_EXP+30.w=$(printf '%04x' "$want"):002f" || true
    fi
  done
  for dev in "$DSP" "$GPU"; do
    v=$(rdi "$dev" CAP_EXP+10.w) || continue
    if (( v & 3 )); then
      warn "ASPM was re-enabled on $dev; turning it off again"
      each_link aspm_off_link
      break
    fi
  done
  check_alive || die "The GPU stopped answering after the driver loaded. Don't start anything on it; reboot."
  cur=$(cur_gen "$GPU")
  (( cur <= gen )) || warn "The link is now at $(gen_name "$cur"), above the lock. Don't use the eGPU; reboot and report this."
  show_state

  step "5/5 Clocks: $clocks"
  set_clocks "$clocks"
  log "Setup finished: Gen$gen lock, clocks=$clocks"
  flush_logs

  if (( ! SERVICE )) && [[ -t 1 ]]; then
    cat <<EOF

== Ready. The eGPU link is locked at $(gen_name "$gen") and the NVIDIA driver is loaded.
   Start games with prime-run (Steam launch options: prime-run %command%).
   If the laptop ever resets, after it boots again run:
       sudo journalctl -b -1 -t $TAG   (how far this script got)
       sudo journalctl -b 0 -g "reset reason"   (why the laptop reset)
EOF
  fi
}

cmd_status() {
  local state gen
  preflight
  step "Automatic setup"
  if auto_installed; then
    gen=$(sed -nE 's/^ExecStart=.* run ([1-4]) .*/\1/p' "$UNIT_FILE" | head -n1)
    log "Installed: locks the link at $(gen_name "${gen:-0}") whenever the eGPU appears"
    state=$(systemctl is-active "$UNIT_NAME" 2>/dev/null)
    case $state in
      active)     log "In this boot: done (the service ran successfully)" ;;
      activating) log "In this boot: running right now" ;;
      failed)     warn "In this boot: the service FAILED. Its last messages:" ;;
      *)          log "In this boot: has not run yet" ;;
    esac
    if [[ $state == failed || $state == activating ]]; then
      journalctl -b -u "$UNIT_NAME" -n 4 -o cat --no-pager 2>/dev/null | sed 's/^/      /'
    fi
  else
    log "Not installed ('$CMD install' makes the fix permanent)"
  fi
  warn_conflicts

  step "Driver autoload blocks"
  if cmdline_active; then log "Boot blacklist: active in this boot"; else log "Boot blacklist: not active in this boot"; fi
  if modconf_active; then log "Block for apps / nvidia-modprobe: in place ($MODCONF)"; else log "Block for apps / nvidia-modprobe: not in place"; fi
  if driver_loaded; then log "NVIDIA driver: loaded"; else log "NVIDIA driver: not loaded"; fi

  discover
  step "eGPU link state"
  log "Path from GPU to the laptop: ${CHAIN[*]}"
  show_state
  if check_alive; then log "GPU answers on the bus"; else warn "GPU does NOT answer on the bus"; fi
  if driver_loaded && command -v nvidia-smi >/dev/null; then
    nvidia-smi --query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,clocks.gr,clocks.mem,power.draw --format=csv
  elif auto_installed && [[ ${state:-} != active && ${state:-} != activating ]]; then
    log "The eGPU is connected but not set up in this boot. Start it now with:  sudo systemctl start $UNIT_NAME"
  fi
}

write_file() {   # write_file PATH CONTENT
  mkdir -p "$(dirname "$1")" || die "Could not create $(dirname "$1")"
  printf '%s\n' "$2" > "$1" || die "Could not write $1"
  log "Wrote $1"
}

cmd_install() {
  local gen=${1:-4} tmp
  [[ $gen =~ ^[1-4]$ ]] || { usage; die "GEN must be 1, 2, 3 or 4"; }
  preflight
  command -v systemctl >/dev/null || die "systemctl not found"

  step "1/3 Blocking automatic loading of the NVIDIA driver"
  apply_blocks

  step "2/3 Installing the script as $INSTALL_BIN"
  if [[ $SELF == "$(readlink -f "$INSTALL_BIN" 2>/dev/null)" ]]; then
    log "Already running the installed copy"
  else
    mkdir -p "$(dirname "$INSTALL_BIN")" || die "Could not create $(dirname "$INSTALL_BIN")"
    tmp="$INSTALL_BIN.new.$$"
    if install -m 0755 "$SELF" "$tmp" && mv -f "$tmp" "$INSTALL_BIN"; then
      log "Installed $INSTALL_BIN"
    else
      rm -f "$tmp"
      die "Could not install $INSTALL_BIN"
    fi
  fi

  step "3/3 Running it automatically whenever the eGPU appears"
  write_file "$UNIT_FILE" "$(unit_text "$gen")"
  write_file "$RULE_FILE" "$RULE_TEXT"
  systemctl daemon-reload || warn "systemctl daemon-reload failed"
  udevadm control --reload || warn "udevadm control --reload failed"
  warn_conflicts

  cat <<EOF

== Done. From now on, whenever the eGPU appears (at boot, or when you plug it in), the
   service locks its link at $(gen_name "$gen") and then loads the NVIDIA driver. Nothing
   else can load the driver first, and at boot the login screen waits until it's done.

   Test it: reboot with the box connected, then run:
       sudo egpu-linklock status
   It should say the service ran and the link is locked at $(gen_name "$gen").

   The copy you ran this from is no longer needed. To remove everything again:
       sudo egpu-linklock uninstall
EOF
}

cmd_uninstall() {
  preflight
  step "Removing the automatic setup"
  local f
  for f in "$RULE_FILE" "$UNIT_FILE"; do
    if [[ -f $f ]]; then
      rm -f "$f" || die "Could not remove $f"
      log "Removed $f"
    fi
  done
  systemctl daemon-reload 2>/dev/null || true
  udevadm control --reload 2>/dev/null || true

  step "Removing the driver-autoload blocks"
  remove_blocks

  if [[ -f $INSTALL_BIN ]]; then
    rm -f "$INSTALL_BIN" || die "Could not remove $INSTALL_BIN"
    step "Removed $INSTALL_BIN"
  fi

  cat <<EOF

== Done. Reboot to return to the normal setup. Note: without the link lock, the NVIDIA
   driver loads at boot as before, and rendering on the eGPU will reset the laptop again.
EOF
}

cmd_prepare() {
  preflight
  step "Blocking automatic loading of the NVIDIA driver"
  apply_blocks
  cat <<EOF

== Done. Reboot now. After the reboot the eGPU stays unused until you run:
       $CMD run 4 none
   To have that happen automatically instead:  $CMD install
EOF
}

case ${1:-} in
  install)   shift; cmd_install "$@" ;;
  uninstall|undo) cmd_uninstall ;;
  status)    cmd_status ;;
  run)       shift; cmd_run "$@" ;;
  prepare)   cmd_prepare ;;
  -h|--help|help) usage ;;
  *) usage; exit 1 ;;
esac
