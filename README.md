# Bird Atlas

**Find out which birds are calling outside your window.** Bird Atlas uses BirdNET-Go to identify calls on a Raspberry Pi or home server. Open the dashboard on your phone to replay a clip, see when you last heard that species and compare its call with a field recording.

<p align="center">
  <a href="docs/assembly/window-station.jpg"><img src="docs/assembly/window-station.jpg" width="32%" alt="Bird Atlas attached to a snowy window with two suction cups, its e-paper display facing the glass"></a>
  <a href="docs/assembly/front-and-horn.jpg"><img src="docs/assembly/front-and-horn.jpg" width="32%" alt="Two finished stations showing the clear front lid and the flared microphone horn on the back"></a>
  <a href="docs/assembly/inside-the-case.jpg"><img src="docs/assembly/inside-the-case.jpg" width="32%" alt="Open station showing the microphone and USB adapters beside the Raspberry Pi, audio board and display"></a>
</p>

*On the window, on the workbench and inside the case. Select any photo to enlarge it.*

## Build a window station

The clear lid faces the window so you can read the display from indoors. The black horn faces out, with the microphone just behind its opening. A single USB-C cable runs down from the case.

**[Assemble the pictured station](docs/assembly/README.md)** · [3D print files](docs/assembly/README.md#1-print-and-test-the-fit) · [E-paper driver](station-epaper/README.md)

The illustrated guide covers parts, wiring, mounting and your first recording. **Check the horn before drilling.** The [earlier OLED build (22-page PDF)](output/pdf/BirdNET-field-station-build-guide.pdf) uses a separate screw-on horn with a different hole pattern.

## Get started

- **Raspberry Pi** · [Prepare the recorder kit](station-lab/README.md#rebuild-the-installation-kit-on-the-prepared-mac) and [set up Wi-Fi from your phone](station-lab/pi-kit/README.md#phone-wi-fi-setup).
- **Home server** · [Set up the recorder](station-container/README.md) and bookmark [http://bird-atlas/](http://bird-atlas/) on your home network. Recordings and sightings stay on your station.
- **Field guide** · [Build the offline guide](field-guide/README.md) to browse 421 bird species from Greater Chicago and Greater Boston, with photos, range maps and 420 credited recordings.
- **Existing station** · [Upgrade without losing your settings or recordings](UPGRADING.md).

<details>
<summary>Mac installation and sideways OLED screens</summary>

On a Mac with a supported Docker Desktop installation, [build the station bundle and checksum](#build-the-full-station-bundle-from-a-clone) and follow the [Mac installation guide](station-container/MAC.md). For a 2013 Mac Pro running Monterey or older without Docker, see the [native macOS handoff](UPGRADING.md#older-intel-macos-without-docker). That configuration needs a compatible recorder and macOS service adapter and has not been validated.

For a sideways OLED, select **Settings → Station mode → Horizontal mode** and save. The [OLED guide](station-oled/README.md) covers the layout and upgrade requirements.

</details>

## Where the code lives

| Area | Main sources |
| --- | --- |
| Home and Pi pages | [Dashboard templates](activity-mockup/README.md), [live page renderer](activity-mockup/station_pages.py) and [shared scripts and styles](activity-mockup/site_assets.py) |
| Home recorder | [Input supervision](station-container/microphones/inputs.py), [controller](station-container/microphones/server.py), [release installer](station-container/microphones/install.py) and [sign-in service](station-container/access/README.md) |
| Pi and shared recording logic | [Pi kit](station-lab/pi-kit/README.md), [activity queries](station-lab/pi-kit/station_activity.py) and [clip retention](station-lab/pi-kit/retention.py) |
| Window station | [Assembly and parts](docs/assembly/README.md), [e-paper](station-epaper/README.md) and [OLED](station-oled/README.md) |
| Offline guide | [Guide builder, artwork and media credits](field-guide/README.md) |
| Testing | [Station lab](station-lab/README.md) and [Pi endurance checks](station-lab/RELIABILITY.md) |

The home server and Pi use production code under both `activity-mockup/` and `station-lab/`. Keep those directories with the sources. Build products go under `output/`. Lab runs in `outputs/` can include private recordings, device details and test history.

## Build the full station bundle from a clone

For a website update on an existing hub, follow [the home upgrade procedure](UPGRADING.md#existing-linux-home-hub). It uses the installed recognition engine.

For a full base build, first prepare the [native kit and compiler tools](station-lab/README.md#rebuild-the-installation-kit-on-the-prepared-mac). The [home engine builder](station-container/README.md#shared-inference-engine) checks the native build record against the customized BirdNET-Go source. Run the following from the repository root with Python 3.9 or newer. The first container build needs internet access for base images and packages.

```sh
python3 -B field-guide/build.py
python3 -B field-guide/verify.py --archive
python3 -B station-container/build_engine.py
python3 -B station-container/package.py
```

The resulting `output/bird-atlas-station.tar` and `.tar.sha256` are the two files used in the Mac installation guide. To browse the field guide by itself, open `field-guide/dist/index.html` after the first command.

## Run the browser tests

With Node.js 18 or newer and npm, install the pinned development dependencies from the repository root:

```sh
npm ci
npm test
python3 -B field-guide/build.py
npm run test:guide
```

The lockfile pins jsdom 26.1.0 and its dependencies. `npm test` covers Activity, the call game, shared settings and home microphone/phone controls. `test:guide` checks the built offline field guide; pass an extracted guide directory with `npm run test:guide -- /path/to/bird-atlas`. Node.js, npm and `node_modules` are only needed for development tests; the Python website build and deployed station do not require them.

## Check a station release before publishing

Build from a clean checkout of the intended public commit. Check `git remote get-url origin`, `git status --short` and `git rev-parse HEAD` before building. Record that commit and the local installer checksum with the release. Keep home camera inputs and live station data on the station.

The packager removes the build account and group from each tar header, then reopens the finished archive. It checks the installer and embedded website against the allowed files and compares each packaged recording with its credited SHA-256. A failed check stops the build before it replaces the station installer.

For a public build, put distinctive private values such as the station’s full hostname, camera address and absolute home directory in a local file outside the checkout, one value per line. Set the file path before running the build commands above. The packager checks those exact strings in the installer contents, including the decompressed website.

```sh
export BIRD_ATLAS_PRIVATE_MARKERS="$HOME/.config/bird-atlas/private-release-markers.txt"
```

Sweep the public source and extracted installer (including the contents of `site.pyz`) with a secret scanner. Review new media and its embedded metadata. Upload the checked tar and checksum to a draft release tagged at the recorded commit. From the same checkout, download the draft into a fresh directory and compare it with the checksum saved **before** upload.

```sh
source_dir=$PWD
download_dir=$(mktemp -d)
gh release download "$RELEASE_TAG" --repo emilton/bird-atlas-public --dir "$download_dir" --pattern 'bird-atlas-station.tar*' &&
  cmp "$source_dir/output/bird-atlas-station.tar.sha256" "$download_dir/bird-atlas-station.tar.sha256" &&
  (cd "$download_dir" && shasum -a 256 -c "$source_dir/output/bird-atlas-station.tar.sha256") &&
  python3 -B station-container/check_bundle.py "$download_dir/bird-atlas-station.tar" --private-markers "$BIRD_ATLAS_PRIVATE_MARKERS"
```

Set `RELEASE_TAG` to the draft tag. Publish after these checks pass and the tag resolves to the reviewed commit. After publication, repeat the download and checksum check from the public release link.

## Project sources

- [Station services and Compose options](station-container/README.md)
- [Field guide, source data, and media credits](field-guide/README.md)
- [Regional photo packs and BirdNET-Go changes](regional-packs/INSTALL.md)
- [Raspberry Pi kit](station-lab/pi-kit/README.md) and [window station assembly](docs/assembly/README.md)

The source snapshot includes the project's regional-pack changes to BirdNET-Go at upstream revision `2185590c83cb21811d57efcdd1ac11d81acc6244`. The Compose recorder runs the bundled x86-64 engine from `/opt/engine` in the base image pinned in `station-container/Dockerfile`. Upstream license notices and individual media credits accompany their files.

On the home server, [the online proxy](public-bird-atlas/README.md) forwards requests to the same website as [the private bookmark](http://bird-atlas/). Both addresses share microphone selection, activity, the register and saved recordings. Use the [home routing guide](station-container/README.md#home-server-routing) when tracing a request.

The home Mac installation uses the local Compose service. To deploy the optional public-site worker, supply your own station origin and hosting manifest as described in the [public gateway guide](public-bird-atlas/README.md).

BirdNET-Go and the bundled BirdNET models carry noncommercial license terms. Each recording and photograph retains its individual license, including attribution, noncommercial, share-alike, or no-derivatives terms where specified. Credits are included in the field guide and source data. [BirdNET-Go license](birdnet-go/LICENSE) · [Recording credits](field-guide/data/audio.json) · [Regional photo packs](regional-packs/INSTALL.md)
