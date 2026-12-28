# Upgrade an existing Bird Atlas station

Use the reviewed release revision for the website, recorder and media. Check that the checkout includes the installer for your station. Keep the station's current settings and data paths. The installers retain the current site and one verified previous release; observations, recordings and their backups have separate retention policies.

## Build from the updated source

On a build computer with Python 3.9 or newer, update a clean checkout of the intended release and run from its root:

```sh
git rev-parse HEAD
git status --short
python3 -B field-guide/build.py
python3 -B field-guide/verify.py --archive
```

The committed photos, audio, emoji, range maps and pre-rendered spectrograms make the normal build offline. Pillow and FFmpeg are needed only to regenerate image/audio-derived assets. Runtime audio enhancement needs FFmpeg. Existing recorder installations also retain their architecture-specific executable, inference libraries and model files.

Before changing a station, keep a consistent SQLite backup and its referenced clips, plus its private configuration. Use SQLite's backup facility or the recorder's normal shutdown procedure when taking that backup. Record the source revision and installer checksum. Keep private stream URLs, password verifiers, push keys and live data outside Git.

## Existing Linux home hub

This path requires the existing Linux/systemd home-hub layout: `~/.local/share/bird-atlas-container/current`, its nginx gateways, Docker Compose v2 and the station account's audio access. It is not a macOS installer or a bootstrap for an unrelated Compose project.

Build the complete single-site extension:

```sh
python3 -B station-container/microphones/package.py --public-origin https://atlas.example.org
```

Use the station's actual HTTPS origin in place of `https://atlas.example.org`, with no path, query, credentials or fragment. `BIRD_ATLAS_PUBLIC_ORIGIN` provides the same build setting; a bare build disables phone setup using `example.invalid`.

Transfer `output/bird-atlas-home-microphones.tar.gz` and its `.sha256` file together. Keep the previous verified pair until both addresses have passed the checks below. On the station, check the checksum before extracting. Run these commands as the station account for a normal website update.

```sh
umask 077
sha256sum -c bird-atlas-home-microphones.tar.gz.sha256 || exit 1
bird_atlas_stage=$(mktemp -d)
tar -xzf bird-atlas-home-microphones.tar.gz -C "$bird_atlas_stage"
python3 -B "$bird_atlas_stage/install.py"
python3 -B "$HOME/.local/share/bird-atlas-microphones/current/install.py" --check
```

The bundle contains one `site/` for both addresses. Installation preserves the station profile, microphones and their databases/clips. Keep `~/.local/share/bird-atlas-microphones/state/`, including `push/vapid.pem` and `push/push.sqlite3`: these preserve sender identity, shared stars and enrolled phones. The installer preserves gateway/password protection and rollback metadata, and coordinates cleanup with `.home-release.lock`. After replacing the full base station, reinstall the extension with `python3 -B "$bird_atlas_stage/install.py" --replace-platform` in place of the install command above. This selects the new station code even when the website looks unchanged. Then run the installed checker as shown above.

A recorder change restarts the relevant services and can briefly interrupt capture. The installed check compares the running recorder’s files with the staged release. If installation stopped while writing its rollback record, rerun the same verified installer after resolving the cause. It checks the active installation and completes the missing record before cleanup. Keep the prior release and its restore files until the check succeeds.

Verify [http://bird-atlas/](http://bird-atlas/) and the station's configured HTTPS address show the same revision, microphone data, register and playable/downloadable clips. Settings and phone enrollment use the existing station password. A separate public station needs its own configured HTTPS origin and push identity; the included forwarding configuration is not automatic hosting for another account. See the [home-hub operations guide](station-container/README.md#compare-microphones-on-the-home-server).

## Existing Raspberry Pi

To use **Settings → Station mode → Horizontal mode**, upgrade both the website and the [OLED service](station-oled/README.md). The setting takes effect on the next display refresh and persists across restarts. A sleeping screen follows the existing wake schedule.

Build the website, native recorder kit, peripherals and Wi-Fi bundles from one reviewed revision. The delayed microphone restart needs both the portal controller and the recorder’s `auto_capture.py`. Updating the website alone can leave the previous hardware adapter active. Keep the prior verified bundles with their restore metadata. On a disposable test station, check a boot without the microphone, an attachment during a portal visit and an intentional recorder stop. Verify only the hardware-waiting recorder starts when the visit ends.

This path requires the existing ARM64 Pi kit at `~/birdnet-pi-test`, its model/runtime files, Python 3.9+, PyYAML and either the enabled USB settings service or the Wi-Fi portal. Native capture also needs the existing ALSA/Codec Zero configuration. Allow at least 1 GiB free for the installer, extracted site and staging, plus recording space.

Build and transfer the Pi installer and its checksum:

```sh
python3 -B station-lab/pi-kit/atlas-site/package.py --embedded
```

On the Pi, as the existing station user:

```sh
sha256sum -c bird-atlas-pi.pyz.sha256
python3 -B bird-atlas-pi.pyz
```

The installer preserves `~/.config/bird-atlas/` and the observation/clip directories, backs up the previous site/configuration, activates the new release and reloads the enabled website workers. A disabled USB/loopback settings service stays stopped; Wi-Fi-only installations are health-checked through the WLAN address. Its archived backend includes the new game/data/status code; copying HTML alone does not upgrade those APIs.

For a native Codec Zero recorder, the complete trusted ARM64 kit must also contain this revision's startup adapter and `station_mode.py`. Rebuild or obtain that kit from the same reviewed source, verify its archive and `SHA256SUMS`, and run `python3 station.py check` on the Pi before activation. Keep the previous kit for rollback and retain the existing private YAML, database and clip directories. Individual source-file copies invalidate the kit's integrity manifest. The startup adapter enforces one local input and one BirdNET model; a website-only upgrade does not replace it. Install the matching `peripherals/bird-atlas-recorder@.service` template and reload systemd when updating the native service. That template supplies two inference workers, `GOMEMLIMIT=64MiB` and `GOGC=50`; existing local drop-ins may override these values. Confidence thresholds and overlap stay in the saved station profile. Use Settings → Embedded mode → Save changes, then restart the existing recorder service to apply its saved profile.

When the native recorder and WLAN portal units are installed, run these under the existing station account:

```sh
if systemctl --user is-enabled --quiet bird-atlas-settings.service; then systemctl --user restart bird-atlas-settings.service; fi
sudo systemctl restart "bird-atlas-recorder@$(id -un).service"
sudo systemctl restart "bird-atlas-wlan@$(id -un).service"
```

The WLAN portal imports the installed server at startup, so enabled website wrappers must reload after an upgrade. Verify the existing WLAN address returns the current Activity script and guide assets; check USB too only when its worker is enabled. Wi-Fi-only production disables the redundant worker with `systemctl --user disable --now bird-atlas-settings.service`. The WLAN socket remains enabled and activates its worker on the next visit. That worker exits after 120 seconds without requests or active visits, and waits for accepted connections/downloads before closing. Set `BIRD_ATLAS_WEB_IDLE_SECONDS=0` on the WLAN service to keep it running continuously. Check Activity loads after leaving the game, a selected bird's log is ordered by confidence, old clips play/download, a new detection is stored, and Status reports sample time/freshness. Embedded mode keeps the game/static guide available while disabling enhanced playback and live web spectrogram generation. Inference workers are threads within the single detector, not additional microphones. See the [Pi operations and rollback guide](station-lab/pi-kit/README.md#offline-bird-atlas-website).

The Pi installer also updates the native portal-priority controller when the native recorder unit is installed. This step requires noninteractive `sudo`; its files and service state are backed up with the website deployment before activation. In embedded mode, page entry and real interaction claim at most 60 seconds of priority per tab. Page exit releases the tab; an untouched visible page expires, and automatic health/activity/alert polling does not renew it. Recognition resumes after a pause owned by the controller. If a microphone arrived during the visit, the controller also retries an enabled recorder still waiting for hardware. A deliberate stop is preserved. The pause leaves a gap in the recording. USB and WLAN share leases, which expire independently of the browser. Check `sudo systemctl status bird-atlas-portal-priority@$(id -un).service`. The deployment metadata records `native_portal_priority` for restoring matching controller files/service state; the [Pi operations guide](station-lab/pi-kit/README.md#offline-bird-atlas-website) has the rollback command. Rebuilt native kits include and checksum `portal_presence.py`, and the matching peripherals bundle installs the controller; preserve the trusted complete kit rather than patching its manifest manually.

## Older Intel macOS without Docker

The shared web UI, field guide, SQLite read paths and original-clip streaming are Python/static assets. The Linux home-hub and Pi installers above require Linux services and cannot be run as native macOS installers. This repository currently has no validated launchd installation for a 2013 Mac Pro on Monterey or older.

The receiving agent should first record the exact macOS version, Intel CPU features, existing BirdNET-Go executable/backend and library versions, service launcher, database schema/path and clip path. Keep a working recorder intact while checking compatibility. The Atlas data adapter expects BirdNET-Go's v2 SQLite tables (`detections`, `labels`, `label_types`, `taxonomic_classes`). Linux ALSA microphone discovery, systemd management and `/proc` status sampling need macOS adapters; phone alerts need an HTTPS enrollment backend and persistent sender state.

Upstream provides macOS binaries, but their inference-library and CPU requirements must be checked for that particular machine. Current ONNX Runtime defaults to a [macOS 13.3 deployment target](https://onnxruntime.ai/docs/build/inferencing.html), so a current default runtime cannot be assumed compatible with Monterey. A working compatible native binary/backend and a validated launchd/data adapter are prerequisites before describing this as a supported native upgrade. The common website improvements can be carried into that adaptation without replacing its saved observations or clips.

Native live listening and WLAN settings in the December 5 source use the same private `settings-password.scrypt` verifier as the home station. Provision that owner-authorized verifier securely under the Pi's existing `~/.config/bird-atlas/`; do not put it or a plaintext password in an installer, source checkout or shared artifact. Missing verifiers fail closed on WLAN. USB and the verified setup hotspot retain their existing exemptions. Install the matching website, portal-priority controller and native input adapter together; explicit listening owns a separate bounded lease and an exclusive ALSA capture lock. This source has regression coverage; the December 5 Air website deployment is not a native Pi hardware certification.
