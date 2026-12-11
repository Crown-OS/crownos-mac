# GitHub Actions runner for Crown-OS/crownos-mac on this Mac. It runs its own
# Docker daemon (the workflows bind-mount $PWD and $RUNNER_TEMP into build
# containers) and needs --privileged for losetup and btrfs mounts.
FROM ubuntu:24.04
ARG RUNNER_VERSION=2.338.2
ENV DEBIAN_FRONTEND=noninteractive RUNNER_ALLOW_RUNASROOT=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git jq sudo unzip docker.io iptables btrfs-progs \
      python3 python3-cryptography gh tini \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir /opt/runner && curl -fsSL \
      https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-arm64-${RUNNER_VERSION}.tar.gz \
      | tar xz -C /opt/runner && /opt/runner/bin/installdependencies.sh
COPY entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
