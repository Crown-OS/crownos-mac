#!/bin/bash
set -euo pipefail
# A restart keeps the container's files, so clear the last daemon's pid files.
rm -f /var/run/docker.pid /var/run/docker/containerd/containerd.pid
dockerd >/var/log/dockerd.log 2>&1 &
until docker info >/dev/null 2>&1; do sleep 1; done
# The runner's settings live in /runner (a volume), so it registers once.
if [[ ! -f /runner/.runner ]]; then
  cp -a /opt/runner/. /runner/
  cd /runner
  ./config.sh --unattended --url "$REPO_URL" --token "$RUNNER_TOKEN" \
    --name m5-linux --labels m5 --work _work --replace
fi
cd /runner
exec ./run.sh
