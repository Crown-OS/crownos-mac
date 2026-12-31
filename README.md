# CrownOS for Apple Silicon Macs

Builds the CrownOS image that the **CrownOS Installer** app
([crownos-mac-installer](https://github.com/Crown-OS/crownos-mac-installer)) installs on an Apple
Silicon Mac.

CrownOS runs on top of [Aurora Silicon](https://github.com/aurora-silicon)'s Aurora Alarm image.
This repository does not rebuild that image and carries no Mac hardware patches: Aurora owns the
kernel, the GPU drivers, the boot chain and the first-boot setup, and fixes hardware upstream. It
only adds a thin CrownOS layer, so every new Aurora image gets CrownOS without work here.

The iPhone client is in [CrownOS iOS file sharing](https://github.com/Crown-OS/crownos-ios-fileshare).
Unmerged compositor and file-sharing fixes for the Mac image are maintained in
[CrownOS Mac patches](https://github.com/Crown-OS/crownos-mac-patches).

## Existing Apple Silicon Linux systems

The separate `profiles-v*` releases contain the Linux profile assistant and
optimized binaries for all three platforms. For a Mac, start with
`mac-arm64` or select `mac-m1` through `mac-m4` for a supported SoC. See
[the profile guide](https://github.com/Crown-OS/crownos/blob/main/platforms/README.md).
`platform.toml` selects board identifiers. `config/build.patch` sets the
linker page alignment for 16 KiB kernels. The build uses the same package
exclusions as the Aurora image. Profile releases leave the latest installer
image in place.

## How it works

1. **CrownOS packages** (`.github/workflows/packages.yml`, daily and on dispatch). Clones the
   CrownOS workspace (`Crown-OS/crownos`, `main`, all submodules), then compiles every component
   for aarch64 inside the root filesystem of the newest Aurora image, so the binaries link against
   the same libraries the Mac runs. Makes one pacman package per component (as the CrownOS
   release CI does) plus `crownos-base`, `crownos-platform-apple-silicon`, `crownos-keyring` and
   `crownos-release`. For the old `crownos-iso` pin listed in `config/crownos-mac.env`, the build
   replays the Mac patches on the first revision with Apple Silicon packages. Aurora supplies
   the kernel and headers. `build.json` records the upstream ISO commit and the Mac patches commit.
   Publishes them as the prerelease `packages-<run id>` and the rolling `packages` release, which
   is also the `[crownos]` update repository of installed Macs.
2. **CrownOS image** (`.github/workflows/image.yml`, hourly; acts only when Aurora or the packages
   changed). Downloads the newest signed Aurora payload, checks it against the pinned Aurora
   catalog key, and changes only `root.img`:
   - `crownos-mac-install.service` and `/usr/lib/crownos-mac/crownos-mac-install`
   - the `crownos-install` Plymouth theme (CrownOS logo, progress bar, status line)
   - `/var/lib/crownos-mac/repo`: the CrownOS packages and everything they need, resolved against
     this exact image, so the first boot needs no network.

   The ESP, `boot.img` and every other member of the payload stay byte for byte Aurora's. The
   catalog is Aurora's model list with the payload replaced, signed with the CrownOS catalog key,
   and published as the release `image-<run id>`, marked latest.

3. **CrownOS release** (`.github/workflows/release.yml`, from a tag `v<version>`). Makes the stable
   image from the exact pair in `config/release-lock.json`. See [Stable releases](docs/release.md).

The first two workflows make testing builds.

## What the person sees

1. CrownOS Installer on macOS: choose CrownOS, the disk space, and install (Aurora's engine).
2. First start: Aurora's own setup encrypts the disk and makes the owner account.
3. Then, with no question asked, the **Installing CrownOS** splash installs the packages offline
   (a few minutes), sets the owner's shell to fish, enables the CrownOS services and turns on
   automatic sign-in on tty1.
4. The CrownOS desktop opens, and from then on every start goes straight to it (after the disk
   password, when the disk is encrypted). No Arch login prompt.

If the install fails, the Mac starts as plain Aurora, the log is `/var/log/crownos-mac-install.log`
and the next start tries again (three times).

## One-time setup

```sh
python3 scripts/make-catalog-key.py   # writes the public key and prints the private seed
```

- Store the printed private seed in the GitHub Actions secret `CROWNOS_CATALOG_KEY` and in a
  password manager. Never commit the private seed. This repository already has the Actions secret.
  Losing it means installed apps cannot trust new catalogs.
- `keys/crownos-catalog.ed25519.pub` is the public trust key, so it belongs in the repo. Copy it
  into crownos-mac-installer (see its
  README: `keys/`, `macOS/Release/trust-root.ed25519.pub`, the fingerprint in
  `macOS/Packaging/identity.conf`, then regenerate `release.json`).
- Run `CrownOS packages` once, then `CrownOS image`.

## Configuration

- `config/crownos-mac.env`: Aurora repository and profile, workspace and branch, where to publish,
  the installer profile id (`crownos-desktop`) and the boot packages the first boot never upgrades.
- `config/build-packages.list`: build dependencies. Add one when a component fails to link.
- `config/skip-components.list`: workspace submodules that are not built.
- `config/component-overrides.list`: exceptional component overrides. Current Mac fixes are applied
  from `CROWNOS_MAC_PATCHES_REPO` before the package build.
- `config/exclude-packages.list`: `desktop.list` packages that do not belong on a Mac.

## Checks

```sh
python3 -m unittest discover -s tests
```

## Credits

The image is Aurora Silicon's Aurora Alarm, based on Arch Linux ARM. CrownOS is not provided or
endorsed by Aurora Silicon, Arch Linux or Arch Linux ARM.
