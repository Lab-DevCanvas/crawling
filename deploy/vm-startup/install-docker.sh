#!/bin/bash
# GCE startup-script — 새로 만든 기계에 Docker를 설치한다.
#
# 두 배포 스크립트가 `--metadata-from-file`로 **같은 이 파일을** 쓴다. 각자 안에 적어 두면 한쪽만
# 고친 채로 남고, 그 차이는 기계를 새로 만들 때까지 드러나지 않는다.
#
# **IPv4를 강제하는 이유**: 이 네트워크의 기계에는 IPv6 경로가 없는데 apt는 IPv6 주소를 먼저
# 고른다. 그러면 `Network is unreachable`로 설치가 실패한다 — 그런데 startup-script의 실패는
# 인스턴스 생성을 실패시키지 않으므로 **Docker 없는 기계가 성공처럼 보인다.** 그 상태는 다음
# 단계에서 `docker: command not found`로만 드러난다.
set -eu
if command -v docker >/dev/null 2>&1; then exit 0; fi
apt-get -o Acquire::ForceIPv4=true update
apt-get -o Acquire::ForceIPv4=true install -y docker.io
systemctl enable --now docker
