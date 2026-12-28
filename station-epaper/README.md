# Bird Atlas e-paper display

The Raspberry Pi renderer uses a black-and-white Waveshare 2.13-inch V4 on the 40-pin header. **Check GPIO24 before fitting the panel.** Follow the [pin map and commissioning guide](EPAPER.md) for a Zero 2 W with Codec Zero. GPIO24 is the panel’s BUSY output and must stay an input on the Pi. Leave the red D3 LED in place.

[Window station assembly](../docs/assembly/README.md) · [First installation](#first-installation-on-a-prepared-pi) · [Boot configuration](EPAPER.md#boot-configuration)

## On screen

- Startup shows the bird in headphones, the BirdNET version, the station address and the installed Bird Atlas build date. **Starting** uses the same row as **Listening**, **Live feed** and **Waiting for recorder**.
- The divider stays 26 pixels from the bottom in both orientations. The startup date gives way to a single centered clock showing when the live screen last changed.
- At 8 PM local time, [Heard Today](EPAPER.md#heard-today) shows each saved bird recording with its own plot and original time for five minutes. Live activity has priority. The display returns to Listening after the last recording or 30 minutes before sunrise, whichever comes first.
- The physical panel can show a provisional identification while the recorder decides whether to keep the detection. It can show birds and 96 nonhuman environmental sounds with matching illustrations. Human sounds are excluded.
- A bird outside the regional guide or missing its artwork keeps the headphone bird with two question marks, even when the spectrogram appears.
- The bird and its bold common name stay in place. The scientific name sits halfway between the common name and the divider, with five clear rows between wrapped lines. It stays visible for at least ten seconds before the spectrogram can replace it. Time visible before confirmation counts. If audio is missing, the names stay visible. The five-minute timer starts at confirmation. A new detection can take over immediately.
- The clock advances every five minutes and on content changes. The panel does a full refresh when entering or leaving a sighting and on the first status update each hour. [Partial updates](EPAPER.md#refresh-behavior) handle successive sightings and the switch from the scientific name to the spectrogram.
- The plot uses the bird’s own recording. It spans two seconds and 0–8 kHz. A worker reads the WAV near the detection, checks neighboring windows when it finds silent padding, and discards superseded results. Missing audio leaves the portrait and name visible.

In **Settings → Station mode**, save **Horizontal mode** for 250 × 122, or clear it for 122 × 250. Both the panel and **Status → Current screen** use this setting. The web preview keeps pending detections private. The older OLED dashboard may stretch the preview. Check the physical screen for the correct proportions. The reference installation uses `ROTATION=270` in either orientation.

## Build and check

This optional driver is for an existing Bird Atlas Pi with a commissioned Waveshare 2.13-inch V4 display. The older OLED driver in `station-oled/` remains available separately. Both use the same installed service path, so install only the driver for the attached panel. The standard OLED peripheral installer is not an e-paper upgrade path.

Run the commands below from the repository root with Python 3.12, Pillow, NumPy and PyYAML installed. The driver tests simulate the controller. Only a hardware check can verify the pins, the display and continued microphone capture.

The historical package name, service name and paths remain in use so existing stations keep their configuration. The archive includes the systemd unit and expects the existing Pi runtime with gpiod 2.3.0, spidev, Pillow, NumPy and PyYAML. Select `BIRD_ATLAS_DISPLAY_DRIVER=epd2in13-v4` in `/etc/birdnet-oled.conf` for commissioned hardware. An unconfigured station uses `virtual` without touching the header. See [the example configuration](birdnet-oled.conf.example) for recorder paths.

```sh
python3 -B station-epaper/package_service.py
python3 -B -m unittest discover -s station-epaper
python3 -B station-epaper/examples.py
```

The package is written to `output/station-epaper/birdnet-oled.tar.gz`. The optional examples use Pillow, NumPy, FFmpeg and the three credited clips in `field-guide/media/audio/`. Supply `--ffmpeg /path/to/ffmpeg` if needed. The default preview directory is `output/station-epaper/epaper`.

On the Pi, check `systemctl status "birdnet-oled@$USER.service"` and `journalctl -u "birdnet-oled@$USER.service" -b -n 30`. A successful update logs its region, data size, BUSY duration and final idle state. The preview is an atomic PNG in the service account’s RAM directory. Both services can override that path with `BIRD_ATLAS_SCREEN_FILE`. See [display rollback](EPAPER.md#roll-back-the-display) for recovery.

The physical driver listens for [server-sent events](pending_detections.py) from the recorder on the Pi. It skips old detections and ignores duplicate updates after reconnecting. It neither reads the recorder’s privacy log nor keeps a second event history. Saved detections still come from the database if the live stream drops.

The home website and the existing OLED installer keep their current drivers. This package is specific to Pi e-paper installations.

## First installation on a prepared Pi

These steps assume a working Bird Atlas recorder on Raspberry Pi OS Lite 64-bit. The display uses the same service name and directory as the OLED driver. Keep the e-paper panel disconnected until the boot and pin checks pass. If an OLED service is already installed, stop it and save its unit, configuration, software and boot settings before switching drivers.

1. Follow the [boot configuration](EPAPER.md#boot-configuration) for the green Codec Zero. Reboot without the e-paper panel. Confirm the recorder still captures audio.
2. Build the archive above. From `output/station-epaper/`, run `shasum -a 256 birdnet-oled.tar.gz > birdnet-oled.tar.gz.sha256` and transfer both files to the recorder account on the Pi.
3. On the Pi, run the commands below from the directory containing both files. These commands assume a **fresh display installation**. The first three checks stop the installation if a display already exists. For an existing installation, use the [update notes](#updating-an-existing-e-paper-station).

```sh
(
  set -eu
  test ! -e /opt/birdnet-oled
  test ! -e /etc/birdnet-oled.conf
  test ! -e /etc/systemd/system/birdnet-oled@.service
  sha256sum -c birdnet-oled.tar.gz.sha256
  sudo apt install python3-venv python3-pil python3-numpy python3-yaml python3-spidev
  sudo tar --no-same-owner -xzf birdnet-oled.tar.gz -C /opt
  sudo python3 -m venv --system-site-packages /opt/birdnet-oled/venv
  sudo /opt/birdnet-oled/venv/bin/python -m pip install gpiod==2.3.0
  cd /opt/birdnet-oled/station-oled
  sudo install -m 644 birdnet-oled@.service /etc/systemd/system/
  sed "s|/home/birdnet/|$HOME/|g" birdnet-oled.conf.example | sudo tee /etc/birdnet-oled.conf >/dev/null
  sudo systemctl daemon-reload
)
```

4. Check the paths in `/etc/birdnet-oled.conf` against the active recorder. Keep `BIRD_ATLAS_DISPLAY_DRIVER=virtual` during setup. Run `id -nG` and confirm the recorder account belongs to `gpio` and `spi`. If needed, run `sudo usermod -aG gpio,spi "$USER"`, then sign out and back in.
5. Run the [pin checks](EPAPER.md#check-and-commission-the-driver) from `/opt/birdnet-oled/station-oled`. Stop if GPIO24 is driven or SPI is unavailable. Power down, unplug all power and [fit the panel](../docs/assembly/README.md#5-fit-the-display-and-seat-the-stack). Reconnect power.
6. After the hardware checks, set `BIRD_ATLAS_DISPLAY_DRIVER=epd2in13-v4` with `sudoedit /etc/birdnet-oled.conf`. Run `sudo systemctl enable --now "birdnet-oled@$USER.service"`. Check the journal and watch for a full refresh. Confirm that audio capture continues and that a new saved call plays in the dashboard.

## Updating an existing e-paper station

Check the archive checksum and follow the [hardware checks](EPAPER.md#check-and-commission-the-driver) before enabling the driver. Keep a verified copy of the current display files, configuration and unit for rollback. Stage the archive outside the active installation. The archive root is `birdnet-oled/` and the runtime directory under it is `station-oled/`. Keep the station’s existing Python environment, recorder paths, settings and display rotation. Check that the saved account can read the WAVs and open the observations database in read-only mode.

After replacing the display payload, restart only the display unit. Verify the current screen, a completed refresh and ongoing recorder activity. Restore the previous payload if these checks fail. The archive has no credentials or station recordings.

## Recording credits

The three example plots are one-bit adaptations of excerpts from these recordings under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).

- Blue Jay, 1–3 s, recorded by Melani Sleder. [XC356764](https://xeno-canto.org/356764)
- Northern Cardinal, 12–14 s, recorded by Matt Wistrand. [XC415887](https://xeno-canto.org/415887)
- Belted Kingfisher, 2–4 s, recorded by Paul Marvin. [XC448752](https://xeno-canto.org/448752)
