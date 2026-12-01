#!/usr/bin/env bash
# 이 기계의 **바깥 주소를 알린다** — 기동할 때마다, 그리고 주소가 바뀔 때마다.
#
# 실행법:
#   sudo bash scripts/report_ip.sh install <역할>   # 부팅마다 돌도록 설치한다
#   sudo bash scripts/report_ip.sh report <역할>    # 지금 한 번 알린다
#
# 역할은 `api` · `rag` · `airflow` 중 하나다. 그 이름이 알림에 그대로 실린다.
#
# ## 왜 필요한가
#
# 고정 주소를 쓰지 않기로 했다. 고정 주소는 **쓰지 않아도 과금되고**, 기계를 지웠다 다시
# 세우는 동안에도 계속 돈이 나간다. 대신 기계가 뜰 때마다 주소가 달라지므로, 그 주소를
# **사람이 찾아다녀야 하는 상태**가 된다 — 이 스크립트가 그 일을 없앤다.
#
# 주소는 메타데이터 서버에서 읽는다. 바깥 서비스에 물어보지 않는 이유: 그 서비스가 죽으면
# 알림도 함께 죽고, 그러면 **주소를 모르는데 모른다는 사실조차 모르게** 된다.
#
# ## 언제 보내는가
#
# 유동 주소는 기계가 멈췄다 뜰 때 바뀐다. 그래서 부팅 때 한 번 보내면 바뀐 주소를 놓치지
# 않는다. 그 뒤로는 주기적으로 확인해 **달라졌을 때만** 보낸다 — 같은 주소를 반복해서
# 보내면 그 알림은 한 달 안에 아무도 보지 않는 알림이 된다.
set -euo pipefail

ACTION="${1:-report}"
ROLE="${2:-unknown}"
STATE_FILE="/var/lib/taco/last-ip-${ROLE}"
# 이 스크립트 전용 설정을 먼저 보고, 없으면 수집 기계의 환경파일을 본다. 전용 파일을 두는
# 이유: 기계마다 환경파일의 이름과 자리가 달라, 하나로 고정하면 **그 파일이 없는 기계에서
# 알림이 조용히 사라진다** — 실제로 그렇게 두 기계가 빠졌다.
ENV_FILE="${ENV_FILE:-/etc/taco/report-ip.env}"
FALLBACK_ENV_FILE="/etc/taco/collector.env"
#: 주소가 바뀌었을 때 그 기계가 더 할 일. 없으면 아무것도 하지 않는다.
CHANGE_HOOK="${CHANGE_HOOK:-/opt/taco/on-ip-change.sh}"
META="http://metadata.google.internal/computeMetadata/v1/instance"

current_ip() {
  curl -fsS -H 'Metadata-Flavor: Google' -m 5 \
    "${META}/network-interfaces/0/access-configs/0/external-ip" 2>/dev/null || echo ""
}

webhook() {
  # 웹훅 주소는 기계의 환경파일이 소유한다 — 이 스크립트에 적지 않는다.
  local file
  for file in "$ENV_FILE" "$FALLBACK_ENV_FILE"; do
    if [ -r "$file" ]; then
      local value
      value="$(sed -n 's/^FAILURE_WEBHOOK_URL=//p' "$file" | tail -1)"
      if [ -n "$value" ]; then
        printf '%s' "$value"
        return 0
      fi
    fi
  done
  return 0
}

# 보냈으면 0, 보내지 못했으면 0이 아닌 값을 돌려준다. **부르는 쪽이 그것을 보고 기록을
# 남길지 정한다** — 보내지 못했는데 기록하면 그 주소는 "이미 알린 것"이 되어 영영 안 알린다.
send() {
  local url ip body
  url="$(webhook)"
  ip="$1"
  if [ -z "$url" ]; then
    echo "웹훅 주소가 없어 알리지 못했다 — $ENV_FILE 또는 $FALLBACK_ENV_FILE 의 FAILURE_WEBHOOK_URL" >&2
    return 1
  fi
  # 역할과 주소만 싣는다. 비밀값도, 요청 본문도 싣지 않는다.
  body=$(printf '{"content":"**서버가 떴다** · 역할 `%s` · 주소 `%s` · %s"}' \
    "$ROLE" "$ip" "$(date -u +%Y-%m-%dT%H:%M:%SZ)")
  curl -fsS -m 10 -H 'Content-Type: application/json' -d "$body" "$url" >/dev/null \
    || echo "알림 전송 실패 — 주소는 $ip" >&2
}

do_report() {
  local ip previous
  ip="$(current_ip)"
  if [ -z "$ip" ]; then
    echo "바깥 주소를 읽지 못했다" >&2
    exit 1
  fi
  install -d -m 755 "$(dirname "$STATE_FILE")"
  previous="$(cat "$STATE_FILE" 2>/dev/null || echo "")"
  # 바뀌지 않았으면 보내지 않는다 — 같은 알림이 반복되면 아무도 보지 않게 된다.
  if [ "$ip" = "$previous" ] && [ "${FORCE:-}" != "1" ]; then
    exit 0
  fi
  # 주소가 바뀌었을 때 **그 기계가 따로 해야 하는 일**을 먼저 한다. RAG 기계가 그 예다 —
  # 그 기계의 인증서는 도메인이 아니라 **주소 자체로** 발급돼서, 주소가 바뀌면 그 인증서가
  # 더 이상 맞지 않는다. 사람이 알아차리고 다시 발급할 때까지 검색이 막히는데, 그 사이를
  # 메우는 것이 이 자리다. 그 일은 기계마다 다르므로 **이 스크립트가 알지 않는다.**
  if [ -x "$CHANGE_HOOK" ]; then
    if ! "$CHANGE_HOOK" "$ip"; then
      echo "주소 변경 후속 작업이 실패했다 — $CHANGE_HOOK" >&2
    fi
  fi
  # 보내지 못했으면 **기록하지 않는다.** 그래야 다음 회차가 다시 시도한다.
  if send "$ip"; then
    printf '%s' "$ip" > "$STATE_FILE"
  else
    exit 1
  fi
}

do_install() {
  install -d -m 755 /opt/taco
  install -m 755 "$0" /opt/taco/report_ip.sh
  cat > /etc/systemd/system/taco-ip-report.service <<UNIT
[Unit]
Description=이 기계의 바깥 주소를 알린다
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
Environment=FORCE=1
ExecStart=/opt/taco/report_ip.sh report ${ROLE}
UNIT
  # 부팅 뒤 한 번, 그리고 5분마다 확인한다. 주소가 그대로면 아무것도 보내지 않는다.
  cat > /etc/systemd/system/taco-ip-report.timer <<UNIT
[Unit]
Description=바깥 주소가 바뀌었는지 본다

[Timer]
OnBootSec=30s
OnUnitActiveSec=5min
Unit=taco-ip-report-check.service

[Install]
WantedBy=timers.target
UNIT
  cat > /etc/systemd/system/taco-ip-report-check.service <<UNIT
[Unit]
Description=바깥 주소가 바뀌었으면 알린다

[Service]
Type=oneshot
ExecStart=/opt/taco/report_ip.sh report ${ROLE}
UNIT
  systemctl daemon-reload
  systemctl enable --now taco-ip-report.service taco-ip-report.timer >/dev/null
  echo "설치 완료 — 역할 ${ROLE}"
}

case "$ACTION" in
  install) do_install ;;
  report) do_report ;;
  *) echo "쓰는 법: $0 {install|report} <역할>" >&2; exit 2 ;;
esac
