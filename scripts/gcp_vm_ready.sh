#!/usr/bin/env bash
# 기계가 **명령을 받을 수 있고 Docker가 들어 있는지** 확인될 때까지 기다린다.
#
# 배포 스크립트가 `source`해서 쓴다 — 직접 실행하지 않는다.
#
# 왜 고정 시간 대기를 쓰지 않는가: 전에는 `sleep 60`이었다. 그 숫자는 "보통 그 정도면 끝난다"는
# 짐작이고, 설치가 **실패했을 때도 똑같이 60초가 지난다.** 그래서 배포는 멈추지 않고 다음 단계로
# 갔고, 거기서 `docker: command not found`가 났다 — 원인(설치 실패)과 증상(다음 단계 실패)이
# 서로 다른 단계에 떨어져 있으면 읽는 사람이 설치를 의심하지 않는다.
#
# 여기서 기다리는 것은 두 가지다. 기계가 SSH를 받는 것과, Docker가 실제로 있는 것. 둘을 한
# 호출로 묻는다 — SSH만 확인하면 설치 중인 기계를 준비됐다고 부른다.

# 기계의 실행 로그 보관 정책. 컨테이너 로그를 journald로 보내고 journald가 보관 기간과 크기를
# 둘 다 제한한다.
#
# 왜 Docker 기본 로그가 아닌가: 크기로만 회전해 "얼마나 오래"를 보장하지 못하고, 컨테이너를 교체하면
# 로그가 함께 사라진다. 2026-10-31 OOM의 전후 로그가 그렇게 없어져 원인을 커널 기록으로 되짚어야 했다.
# 크기 상한을 함께 두는 이유: 기간 안에도 디스크를 다 쓸 수 있고, 그러면 다음 배포가 빌드 중에 실패한다.
#
# ## `ForwardToSyslog=no`인 이유 — 같은 줄을 두 번 저장하고 있었다
#
# 2026-12-12 오케스트레이터 기계의 디스크가 84%였다. 보관 설정은 journal을 500M로 묶고 있었는데,
# journald가 **받은 줄을 syslog로도 넘기고 있어서** `/var/log/syslog`와 `/var/log/user.log`가
# 그 상한 밖에서 따로 310M까지 자랐다 — 같은 내용이 두 벌 있었고, 그 두 벌째에는 아무 상한도
# 걸려 있지 않았다. 넘기기를 끊으면 두 벌째가 생기지 않는다. 사람이 로그를 읽는 길은 문서 전부가
# `journalctl`이므로(컨테이너도 `--log-driver journald`를 쓴다) 읽는 쪽은 달라지지 않는다.
#
# 이미 쌓인 두 벌째는 **배포마다 비운다.** 넘기기를 끊은 뒤 그 파일에 남는 것은 끊기 전의 것이고,
# 빈 파일을 다시 비우는 일은 값이 없지만 해도 없다 — 누가 넘기기를 되살려도 이 자리가 되돌린다.
# 쓰는 곳은 원격 명령 안이라 한 줄로 둔다.
LOG_RETENTION_REMOTE_COMMAND="sudo mkdir -p /etc/systemd/journald.conf.d && printf '[Journal]\\nStorage=persistent\\nMaxRetentionSec=14day\\nSystemMaxUse=200M\\nForwardToSyslog=no\\n' | sudo tee /etc/systemd/journald.conf.d/taco-retention.conf >/dev/null && sudo systemctl restart systemd-journald && sudo journalctl --vacuum-size=200M >/dev/null 2>&1; sudo rm -f /var/log/syslog.* /var/log/user.log.* >/dev/null 2>&1; sudo truncate -s 0 /var/log/syslog /var/log/user.log >/dev/null 2>&1 || true"

# 자동 수정 고리의 자격증명 두 개를 `~/crawling/.env`에서 **빼서** `/opt/taco/repair.env`에 쓴다.
#
# 따로 두는 이유: 고리의 컨테이너는 모형이 쓴 코드를 실행하므로 고리가 쓰는 값만 받아야 한다.
# 특히 `ANTHROPIC_API_KEY`가 들어가면 구독 자격증명보다 우선해 종량 과금으로 실행된다.
#
# 원래 파일에서 지우는 이유: 그 파일은 API·수집·마케팅 컨테이너가 받는다. 저장소에 쓸 수 있는
# 토큰이 바깥에서 접속하는 컨테이너에 있을 이유가 없다.
REPAIR_CREDENTIAL_LINES='^(CLAUDE_CODE_OAUTH_TOKEN|GH_TOKEN)='
REPAIR_CREDENTIALS_REMOTE_COMMAND="( umask 077 && cd ~/crawling && grep -E '$REPAIR_CREDENTIAL_LINES' .env > .env.repair && grep -vE '$REPAIR_CREDENTIAL_LINES' .env > .env.rest && sudo install -d -m 755 /opt/taco && sudo install -m 640 -o root -g docker .env.repair /opt/taco/repair.env && rm -f .env.repair && mv .env.rest .env ) || { echo '고리 자격증명을 나누지 못했다' >&2; exit 1; }"

# 배포가 끝난 기계의 디스크를 **읽어서 말한다.**
#
# 왜 80%에서 멈추지 않는가: 고장이 수리를 막게 되기 때문이다 — 디스크가 81%인 날에 운영 API의
# 긴급 수정도 올라가지 못하게 된다. 그래서 80%는 **소리내어 알리고**, 90%에서 멈춘다. 90%는
# 의견이 아니라 사실에 가깝다: 이미지 하나가 3GB를 넘는 기계에서 그 위로는 다음 빌드가 자리를
# 못 찾아 어차피 실패하고, 그때 실패하면 원인이 '빌드'로 보여 디스크를 의심하지 않게 된다.
require_disk_headroom() {
  local vm_name="$1" zone="$2" used

  used=$(gcloud compute ssh --quiet "$vm_name" --zone="$zone" \
    --command="df --output=pcent / | tail -1" 2>/dev/null | tr -dc '0-9')
  if [ -z "$used" ]; then
    echo "  디스크를 읽지 못했다 — 사람이 봐야 한다: gcloud compute ssh $vm_name --zone=$zone --command='df -h /'" >&2
    return 0
  fi

  echo "  디스크 ${used}% 사용"
  if [ "$used" -ge 90 ]; then
    echo "  멈춘다 — ${used}%에서는 다음 배포가 빌드 중에 자리를 못 찾는다." >&2
    echo "  정리 기준과 절차: docs/deployment-gcp.md '배포 이미지와 디스크 점검'" >&2
    return 1
  fi
  if [ "$used" -ge 80 ]; then
    echo "  디스크가 목표치(80%)를 넘었다 — docs/deployment-gcp.md '배포 이미지와 디스크 점검'을 따라 정리할 것" >&2
  fi
  return 0
}

wait_for_docker() {
  local vm_name="$1" zone="$2" attempts="${3:-30}" attempt

  for attempt in $(seq 1 "$attempts"); do
    if gcloud compute ssh --quiet "$vm_name" --zone="$zone" \
        --command='command -v docker >/dev/null' >/dev/null 2>&1; then
      echo "  준비됨 (시도 ${attempt}회)"
      return 0
    fi
    sleep 10
  done

  echo "  기다림이 끝났는데도 Docker가 없다 — startup-script가 실패했을 수 있다." >&2
  echo "  확인: gcloud compute ssh $vm_name --zone=$zone --command='sudo journalctl -u google-startup-scripts --no-pager | tail -20'" >&2
  return 1
}
