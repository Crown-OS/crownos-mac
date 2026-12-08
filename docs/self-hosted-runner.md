# Self-hosted runner

`packages.yml` builds on the maintainer's Apple Silicon Mac. Its scripts need
Linux (losetup, btrfs mounts, Docker), so the runner is a privileged Linux
container under Docker Desktop, with its own Docker daemon. The image and the
Docker images it builds (the imported Aurora roots) persist in volumes.

`image.yml` stays on GitHub's runners: it moves several GB in and out, which
GitHub's network does far faster than a home connection.

Set up once (Docker Desktop with Start when you sign in turned on, and about
10 GB of memory for big Rust links):

```sh
docker build -t crownos-runner runner/
docker run -d --name crownos-runner --restart unless-stopped --privileged \
  -v crownos-runner:/runner -v crownos-runner-docker:/var/lib/docker \
  -e REPO_URL=https://github.com/aarav50/crownos-mac \
  -e RUNNER_TOKEN="$(gh api -X POST repos/aarav50/crownos-mac/actions/runners/registration-token -q .token)" \
  crownos-runner
```

It registers as `m5-linux` with labels `self-hosted, Linux, ARM64, m5`. While
the Mac is asleep or Docker is not running, package builds wait in the queue.
To move them back to GitHub, set `runs-on: ubuntu-24.04-arm` in packages.yml.
