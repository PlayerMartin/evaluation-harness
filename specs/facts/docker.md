# Docker (verified 2026-12-06, Docker Desktop 4.101.0 / Engine 29.10.1, Docker VMM, Windows 11)

## Disk

- Pulled task images are 2–23 GB each; `environment.delete` doesn't remove them (see harbor.md), so they pile up, one
  per task.
- `docker rmi <tag>` without `--force` refuses while any container, running or stopped, uses the image.
- Harbor starts an attempt with `docker compose up`, which pulls a missing image: an image removed between attempts
  costs a pull, not a failed trial.
- Docker VMM keeps everything in `%LOCALAPPDATA%\Docker\vm-data\DockerDesktop.raw`, a sparse file (0.02 GB on disk
  when empty). It shrinks when images are deleted: on disk it stays about Docker's own total (`docker system df`).
- The containerd image store keeps the compressed download and the unpacked image: on disk an image takes ~3.1× its
  compressed size (protonmail: 5.1–5.4 GB download → 15.7–16.6 GB).
- Dev split task images: 70 GB of unique compressed layers (126 GB if nothing were shared), so ~215 GB on disk to
  keep them all; protonmail alone is 53 GB of it. Images of one repo share base layers; protonmail and NodeBB each
  have two bases, so less.

## Mounts

- A Windows bind mount can't hold symlinks: `ln -s` in the container fails with `Operation not permitted`.
- An image mount (`type: image`, Compose or `docker run --mount`) mounts the image's root filesystem at the target,
  read-only, symlinks intact. Harbor's config `mounts` accept `type: image` and pass it to Compose unchanged.

## SWE-bench Pro v2 task images (all 149 tasks)

- Alpine 3.18 (musl): 41 tasks, all `protonmail/webclients` (11 dev, 30 eval), built on `node:16.20.2-alpine3.18`.
  The other 108 are glibc: Ubuntu 20.04 (14 protonmail), Debian 11 (70), Debian 12 (24 NodeBB).
- The official Node `linux-x64` build (glibc) can't start on Alpine: `cannot execute: required file not found`.
- Node's unofficial `linux-x64-musl` build of v22.23.5 needs a newer libstdc++ than Alpine 3.18's (`Error relocating
  ... symbol not found`). It runs with Alpine 3.21's `libstdc++.so.6` and `libgcc_s.so.1`, loaded through
  `/lib/ld-musl-x86_64.so.1 --library-path <dir> node ...`, which doesn't leak into child processes as
  `LD_LIBRARY_PATH` would.
- Installing Node and Pi 1.5.2 inside a task container at agent setup takes 21–24 s and ~365 MB per attempt.
