# Waveshare 2.13-inch V4 on Bird Atlas

**Check GPIO24 before attaching the display.** This configuration was tested with a Zero 2 W, a green Codec Zero board and D3 intact. An OLED boot configuration that drives pin 18 low conflicts with the HAT.

This guide covers the **black and white 250 × 122 V4, carrier Rev 2.1** used in testing. Leave BS at 0 for four-wire SPI. Other panel variants need their own controller check.

## Locate the red LED

On the green Raspberry Pi Codec Zero, hold the 40-pin header at the top, microphone jack at lower left and blue speaker terminal at lower right. **D3** is the small surface-mount LED just above the bottom-right mounting hole, below the vertical row of four AUX OUT pads. D2 at the top right is green. D1 near the microphone jack indicates power. [Raspberry Pi’s labeled board photograph](https://www.raspberrypi.com/documentation/accessories/images/Codec_Zero_Board_Diagram.jpg) · [Codec Zero specifications](https://www.raspberrypi.com/documentation/accessories/audio.html#raspberry-pi-codec-zero)

Leave D3 fitted. Removing it alone would leave stock firmware driving the line during startup. Never drive GPIO24 from the Pi to turn the LED off. The display controls this line.

## Direct 40-pin socket

Pin numbers below refer to the Raspberry Pi header. Use the black socket aligned at pin 1, both rows fully seated with no offset, and check clearance over the audio jack, terminal and flex cable. Disconnect USB, batteries and any other power before changing the stack. Leave the white eight-pin plug empty, with no Heltec or second supply connected. The OLED and Heltec signal assignments do not apply here.

| HAT signal | Physical pin | BCM GPIO | Direction at Pi |
| --- | ---: | ---: | --- |
| RST | 11 | 17 | Output, low resets |
| **BUSY** | **18** | **24** | **Input only**, high during update. Shared with D3 |
| DIN / SPI0 MOSI | 19 | 10 | Output |
| D/C | 22 | 25 | Output |
| CLK / SPI0 SCLK | 23 | 11 | Output |
| CS / SPI0 CE0 | 24 | 8 | Output, active low |
| Supply through socket | 2, 4 | 5 V rail | Onboard regulator |
| Ground | 6 and other GND pins | — | Common return |

The [Waveshare schematic](https://files.waveshare.com/upload/4/44/2.13inch_e-Paper_HAT_Schematic_diagram.pdf) shows P1 feeding the regulator from the Pi’s 5 V rail. GPIO signals remain 3.3 V. Never apply 5 V to a GPIO. The separate P3 cable has its own supply instructions. No display data returns on MISO. **GPIO18 is physical pin 12**, the Codec Zero clock. The [generic Waveshare Pi helper](https://github.com/waveshareteam/e-Paper/blob/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd/epdconfig.py#L41-L57) claims GPIO18 as power control. The Bird Atlas driver uses SPI0 and only requests GPIO17, 24 and 25.

## Boot configuration

The initial check on three test stations showed GPIO24 as an output held low with no active Linux consumer. SPI0 was disabled. An application switching GPIO24 to input after boot would leave a window for electrical contention.

Back up the original `/boot/firmware/config.txt` separately. Use the following block only with the verified green Codec Zero on a Zero 2 W. Leave the e-paper disconnected during the initial boot checks.

```ini
[all]
# Bird Atlas Waveshare V4 trial on Zero 2 W with Codec Zero
# Skip the HAT GPIO defaults. Load the same audio overlay explicitly.
force_eeprom_read=0
dtoverlay=rpi-codeczero
gpio=24=ip,pn
dtparam=spi=on
```

The [firmware setting](https://www.raspberrypi.com/documentation/computers/config_txt.html#force_eeprom_read) bypasses the audio board’s automatic EEPROM setup. The [explicit audio overlay](https://www.raspberrypi.com/documentation/accessories/audio.html#check-hardware-version) retains the microphone. The HAT product entry disappears from the device tree as expected. This trial changed these settings together, so it does not establish which single setting controls GPIO24 or rule out transients before Linux starts.

After reboot, GPIO24 was an unused input. SPI0.0 was accessible to the recorder account. GPIO18–21 retained their audio functions. Codec Zero captured at 48 kHz. During a seven-second meter check, the recorder completed three more analyses with zero reported lost audio bytes or dropped buffers. The OLED service had the I²C device and recorder stream open, with its preview updating. The new driver also packed a 4,000-byte test frame in memory on the test station. No frame was sent to the HAT.

With the e-paper still absent, a controlled input check alternated the Pi’s weak internal pull-down and pull-up three times. Each phase sampled both pins 100 times with both pins kept as inputs.

| High readings | GPIO24, D3 | GPIO25, reference |
| --- | ---: | ---: |
| Pull-down | 0 of 300 | 0 of 300 |
| Pull-up | 0 of 300 | 300 of 300 |

This is consistent with a load on GPIO24. It does not identify every component on that line, measure voltage or establish how it behaves with the panel attached. The [Pi’s weak pull-up](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio-voltage-specifications) is 50–65 kΩ. The [V4 electrical specifications, page 9](https://files.waveshare.com/wiki/ESP32-S3-LR1121-ePaper-2.13/2.13inch_e-Paper_V4_Specification.pdf#page=9) characterize high output voltage at 100 µA. That test condition alone cannot establish a safe LED load.

## Physical tests on December 22, 2026

The owner fitted the Waveshare directly in place of the OLED with D3 still connected. Both tests used SPI0.0 at 2 MHz, mode 0. The Pi kept GPIO24 as an input throughout.

| Test | Measured at GPIO24 | Owner’s observation |
| --- | --- | --- |
| One landscape test image | Software reset pulse of 1.65 ms, then full refresh of 2.291 s. BUSY went high again in deep sleep and stayed high even with RST low. | Complete image turned sideways. D3 stayed red. |
| Enabled service in portrait, rotation 270 | Full refresh of 2.296 s, then BUSY low. GPIO18 remained the microphone clock. | Upright image and D3 off after refresh. |

The [SSD1680 command table, pages 23 and 26](https://files.seeedstudio.com/wiki/Other_Display/213-epaper/IC%20Driver%20SSD1680%20Datasheet.pdf#page=23) explains the different results. Deep sleep (10h) holds BUSY high. A full F7h update already disables the analog panel drive and oscillator at the end. The service stops there with RST high, leaving the controller in ordinary idle instead of sending the additional deep-sleep command. This differs from the [Waveshare shutdown example](https://github.com/waveshareteam/e-Paper/blob/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd/epd2in13_V4.py#L322-L328).

## Check and commission the driver

The Pi display bundle retains its existing service name and includes `epaper.py`, `epaper_layout.py` and `epaper_art.py`. It uses the existing Pillow and gpiod 2.3.0 installation plus the Raspberry Pi OS `python3-spidev` package. All three stations had spidev available in the display environment. The service account needs the `spi` and `gpio` groups. Without a commissioned driver setting, the service uses a virtual e-paper preview and leaves the header untouched.

With the new bundle extracted, run from its `station-oled` directory as the recorder account. The first command only checks access and GPIO availability. The second reproduces the input comparison on the trial configuration **with the e-paper disconnected**. It restores GPIO24 to pull-off and GPIO25 to pull-down.

```sh
/opt/birdnet-oled/venv/bin/python -B epaper.py
/opt/birdnet-oled/venv/bin/python -B epaper.py --compare-inputs
```

If GPIO24 is driven, stop before fitting the HAT. The weak pull-up test is diagnostic only. On the test station that pull-up failed to raise GPIO24, but the attached panel produced clean digital transitions. For electrical qualification, check the BUSY voltage and transitions with a high-impedance probe, including cold start, reset, a complete refresh and idle. Confirm the image visually, check for audio interference during refresh, and verify that recording continues. A software input check cannot confirm signal margin.

Once the electrical checks permit a bench trial, use `BIRD_ATLAS_DISPLAY_DRIVER=epd2in13-v4` in `/etc/birdnet-oled.conf` with the updated service installed. The driver uses SPI0.0 mode 0 at 2 MHz. It checks for an input before requesting BUSY and requires a high pulse and return to low during both full and partial refreshes. A missing, stuck or implausibly short pulse fails the update. **Status → Current screen** follows confirmed frames while withholding pending detections. It cannot read the glass back. The OLED dashboard in this checkout may stretch the preview. Check the physical screen for the correct proportions.

## Starting up

The startup screen shows the bird in headphones. **Starting** and the BirdNET version occupy the same rows as **Listening** and the network type. The station address and build date appear below them. All screens use Literata, with bold type reserved for the common name.

The divider stays at row 224 in portrait and row 96 in landscape, counting from zero. The 25 rows below it hold the build date at startup, the recorded time during Heard Today and the last screen update time during live operation. The headphone bird and station address keep their positions from startup through Listening, Live feed and Waiting for recorder. A single network message uses the space reserved for the network type and address.

The display can use a packaging date and platform ID in `platform-date.json` alongside `platform-build.json`. The public Pi kit does not supply this optional date file. The display checks that the IDs match. Missing, invalid or mismatched metadata produces **Build date unknown**. Reboots, display updates and clock corrections leave the release date intact.

The cover gets a full refresh at startup. The first status page can replace it after five seconds if the recorder is ready. If startup takes 90 seconds the station prints **Waiting for recorder**. A new detection can interrupt the cover.

## Reading the e-paper display

On live screens the centered clock below the divider gives the Pi’s local time at the last screen update. It advances at five-minute marks and on content changes. A stopped service leaves its last timestamp on the glass.

- **Listening**, **Live feed** and **Waiting for recorder** use the same bird in headphones as the startup screen.
- A bird outside the regional guide or missing its artwork keeps the headphone bird with two question marks, even when the spectrogram appears.
- Only the physical panel shows a tentative identification. It has no status label or plot. **Status → Current screen** shows **Listening** until the recorder confirms the detection. A rejection clears the matching identification. An unconfirmed detection expires after 30 seconds.
- The bird and its bold common name stay in place. The scientific name sits halfway between the common name and the divider, with five clear rows between wrapped lines. Its ten-second minimum starts when the first frame finishes refreshing. Time already visible before confirmation counts toward that minimum. The spectrogram replaces the scientific name once both the timer and the recording are ready. If the clip is missing, both names stay visible.
- A confirmed call stays on screen for up to five minutes from confirmation. Loading audio does not restart that timer. A new detection can take over immediately, and a rejected identification clears immediately.
- The panel can match 96 nonhuman environmental labels to portraits, including dogs, frogs, insects and power tools. Related labels share artwork. Human vocal sounds, non-vocal sounds and whistles are excluded.
- Each 104 × 104 portrait uses solid black and white areas with diagonal lines for shadows. A complete name fits on one page.
- When audio is available, the spectrogram spans two seconds from left to right and 0–8 kHz from bottom to top. The side marks are 2 kHz apart. Dark ink shows prominent sounds. Each of the 112 columns covers about 18 ms, and each of the 48 rows covers about 167 Hz. Every bird uses the same plot size. These are display intervals. The underlying analysis uses overlapping 32 ms windows.
- The home dashboard’s virtual display follows saved birds only. It uses the same plots, clock and five-minute timeout.

### Heard Today

At **8 PM local time** the physical display starts a single pass through that calendar day's saved bird recordings, earliest to latest. Repeated species get separate turns. Each portrait or landscape page opens directly on the bird and its own spectrogram. **HEARD TODAY** replaces the usual heading. **at 10:34** means the call was recorded at 10:34. Replay is visual only. Recording and detection continue.

The display spends five minutes on each recording, starting after the panel refresh. A fresh detection, live listening session or recorder interruption takes precedence. Replay resumes with the remaining time. The next page can include calls saved later that evening. Midnight keeps the same heading and the same recording day. New calls after midnight belong to the next evening.

When the last turn finishes or the time reaches 30 minutes before the next sunrise, the display returns to normal operation. An empty evening stays in Listening. The display skips missing or unreadable WAVs, human and environmental sounds and unsaved identifications. The Pi’s current-screen preview follows these pages. The separate home dashboard stays live.

The [offline sunrise calculation](replay_sun.py) uses the Pi’s local date and time zone. It reads a valid pair of display overrides from `/etc/birdnet-oled.conf`, otherwise the recorder’s configured location in `~/.config/bird-atlas/recorder/field.yaml`, then [Chicago](https://www.timeanddate.com/worldclock/usa/chicago) as a fallback. This leaves recorder settings untouched. The clock must be correct, including after an offline reboot. If the chosen location has no sunrise the next day, the display stays in normal operation.

The service keeps only its last completed position and whether it finished in `~/.local/state/bird-atlas/display-replay.json` (or under `XDG_STATE_HOME`). Restarting the service may restart the current five-minute turn. It does not repeat finished calls. The [replay scheduler](call_replay.py) reads the recorder database in read-only mode and prepares the next plot in the background.

### How provisional identifications work

The physical display listens to the recorder’s local server-sent events (SSE) at `http://127.0.0.1:8080/api/v2/detections/stream`. The [listener](pending_detections.py) reads the pending list, looks up names and artwork locally and wakes the renderer for new detections and decisions. Repeated hits for the same candidate do not restart its timer. The display skips history at startup and remembers recent candidates across reconnects to avoid replaying them.

The display keeps pending events in memory. It neither reads the privacy log nor writes its own detection history. The recorder still decides which clips to keep. The display checks the saved database independently, so a lost stream can interrupt provisional identifications while saved sightings continue to appear.

## Refresh behavior

The panel uses two kinds of screen. Status includes startup, waiting, listening and live feed. Sightings include tentative identifications, confirmed calls and Heard Today pages.

| What changes | Refresh |
| --- | --- |
| First frame, display rotation or recovery after a failed write | Full |
| Status to a sighting, or a sighting back to status | Full |
| First status update in a new local clock hour | Full |
| Another sighting with changed pixels or a new spectrogram | Partial |
| Other clock or status changes, including a clock change during a sighting | Partial |
| Identical pixels in the same orientation, including confirmation before the plot loads | None |

The first full refresh initializes both controller image banks. A partial refresh compares frames **after** applying the mounting rotation. Only the rectangle enclosing changed bytes goes over SPI. The driver waits for BUSY to go high then low and synchronizes both banks in that rectangle. A time change alone leaves the image, name and call plot intact. Both waveforms disable the analog drive and oscillator and leave RST high.

The driver finishes one write before starting another. A refresh waits for the controller to be ready. There is no additional timer between successful writes or limit on consecutive partial updates. After an interrupted write, the driver checks BUSY before resetting and uses a full frame to restore both banks. The timings above describe individual tests. Long-term panel wear and residual ink with frequent sightings remain unmeasured. [Waveshare V4 driver](https://github.com/waveshareteam/e-Paper/blob/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd/epd2in13_V4.py#L271-L302) · [Waveshare operating guidance](https://www.waveshare.net/wiki/2.13inch_e-Paper_HAT_Manual)

The usual **Horizontal mode** preference selects 250 × 122 instead of 122 × 250. `ROTATION=270` reverses the mounting relative to `90`. The panel stores 250 rows of 16 bytes, with six white padding bits per row, matching the Beak-On layout.

## Building the artwork

Run `python3 -B station-epaper/package_service.py` to bundle the [bold portraits](../bird-emoji/epaper/) and their [credits](../bird-emoji/credits.json). The packager checks the color originals and finished PNGs against the artwork manifest. It copies the reviewed files without converting them. A newly added species without a native portrait can still use the previous dot pattern, rendered by Pillow on the build machine or on the Pi.

To regenerate the artwork, run `python3 -B bird-emoji/build_epaper.py`. The display package includes [Literata](fonts/Literata.ttf) and its [SIL Open Font License](fonts/OFL-Literata.txt). The local renderer and home preview use the same font file.

## Roll back the display

Use the verified display files, service unit and configuration you saved before the update. Keep the panel disconnected when reverting to the OLED setup.

1. As the recorder user, run `sudo systemctl stop "birdnet-oled@$USER.service"` and check the backup against the recorded checksums.
2. Restore the display files to their recorded paths. Compare saved settings with current settings before restoring any configuration so that subsequent local changes survive. Leave the recorder, saved observations, clips and boot settings in place.
3. Reload systemd if the unit changed. Start the display service, check the journal for a successful full refresh ending with BUSY low and verify that the microphone is still capturing.

Power down before removing the HAT. Restoring the stock boot configuration while the HAT is attached could cause the Pi to drive BUSY. Keep the original boot configuration backup separate from display software rollback.
