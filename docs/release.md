# Stable releases

A stable release is one fixed pair: an Aurora image and a CrownOS package build that was made against
that image. `config/release-lock.json` names the pair, with SHA-256 digests, and the Mac models that
passed the tests with it. There is no lock file yet, because no pair is qualified.

## Setup

Make a GitHub Actions environment with the name `release` and required reviewers. It needs these
secrets:

| Secret | Value |
| --- | --- |
| `CROWNOS_CATALOG_KEY` | The seed of the Aurora-derived catalog key (`scripts/make-catalog-key.py`) |
| `CROWNOS_SIGNING_KEY` | The armored private key of `packages@crownos.org`, without a passphrase |
| `CROWNOS_REPOSITORY_TOKEN` | A token that can write releases on `Crown-OS/crownos-iso` |

`image.yml` runs without an environment. To give testing images signed updates, put the last two
secrets in the repository too. Without them, a testing image keeps the unsigned `packages` release and
the run shows a warning. A stable release stops without them.

## Make a release

1. Tag the CrownOS version `v<version>` in `crownos-iso`, and point a workspace branch or tag at it.
2. Run **CrownOS packages** with `workspace-ref` set to that branch or tag.
3. Make a testing image from the build. Install it on each Mac model and test the model.
4. Download the pair and pin it:

   ```sh
   scripts/fetch-aurora aurora payload-arch-minimal-<run id>
   gh release download packages-<run id> --repo Crown-OS/crownos-mac --dir packages
   scripts/release_lock.py pin --version <version> --minimum-installer <version> \
     --aurora aurora --packages packages --packages-tag packages-<run id> \
     --model Mac14,2=apple,j413
   ```

   `--model` is `sysctl -n hw.model` and `sysctl -n hw.targettype` of a tested Mac, the second one with
   `apple,` before it and in lowercase. Repeat it for each tested model. Do not add a model that you did not test.
5. Commit the lock and push the tag `v<version>`.

`release.yml` downloads the pair again and stops if one byte is different. It then publishes, in this
order: a draft release with the image, the signed repository `apple-silicon/v<version>`, the signed
repository `apple-silicon/stable`, and the release.

A published `v<version>` repository never changes. The workflow refuses another build for the same
version, and `stable` never goes back to an older version.

Each run uses a separate draft named `draft-<run ID>-<attempt>`. If an upload stops,
rerun the workflow. It leaves the old draft unpublished. Before it publishes, the
workflow checks the release ID, commit and SHA-256 digest of each uploaded file.
If the final version tag already has a release or draft, inspect that release first.

## Files

The GitHub release `v<version>` holds the payload parts, the installer data, `catalog.signed.json`,
`release-lock.json`, `first-boot-packages.sha256` and `SHA256SUMS`. It is never marked latest, because
testing installers read `releases/latest`.

The run also uploads the artifact `crownos-apple-silicon-image` for the distribution catalog:

| File | Contents |
| --- | --- |
| `crownos-apple-silicon-<version>.json` | The image of the `apple-silicon` entry: the signed Aurora-derived catalog, which names the payload parts |
| `release-lock.json` | The pair and the qualified models |
| `first-boot-packages.sha256` | Each package that the first boot installs |
| `SHA256SUMS` | The digests of the files above |

The run summary shows the run ID, the artifact ID and the SHA-256 of the archive. The payload parts are
not in the artifact. The image catalog names them at
`https://github.com/Crown-OS/crownos-mac/releases/download/v<version>/`.

## Updates of installed Macs

A release installs `crownos-platform-apple-silicon`, which writes `/usr/lib/crownos/platform`, and
`crownos-keyring`. Its `/etc/pacman.conf` gets this section:

```ini
[crownos]
SigLevel = Required DatabaseOptional
Server = https://download.crownos.org/repo/apple-silicon/v<version>/$arch
```

A Mac with an older testing image keeps `SigLevel = Optional TrustAll` and the `packages` release. To
move it to the signed testing repository after that repository exists:

```sh
sudo pacman -Syu crownos-keyring crownos-platform-apple-silicon
sudo pacman-key --populate crownos
sudoedit /etc/pacman.conf   # replace the two lines of [crownos]; use testing in place of v<version>
sudo pacman -Syu
```

## Limits

- Arch Linux ARM has no package archive. The packages from its repositories are the current ones on the
  day of the release. The image contains them, and `first-boot-packages.sha256` records them.
- If Aurora deletes a pinned payload release, the pair cannot be built again.
