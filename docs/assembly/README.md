# Assemble the Bird Atlas window station

[Back to Bird Atlas](../../README.md) · [Print files](#1-print-and-test-the-fit) · [Wiring](#3-wire-the-adapters) · [Display setup](../../station-epaper/README.md#first-installation-on-a-prepared-pi) · [Window mount](#6-close-the-case-and-mount-it)

The microphone listens through the horn on the back. The e-paper screen faces the glass so you can see what the station heard from inside. Build and test the recorder on a workbench before fastening it to a window.

<p align="center">
  <a href="front-and-horn.jpg"><img src="front-and-horn.jpg" width="47%" alt="Two stations showing the black printed horn and clear front lid"></a>
  <a href="window-station.jpg"><img src="window-station.jpg" width="47%" alt="Finished station with diagonal suction cups, display facing the window and USB cable pointing down"></a>
</p>

**Choose the right drilling pattern.** This build uses the R7 one-piece backplate with a **2.0 mm** sound port in the case. The [earlier OLED guide](../../output/pdf/BirdNET-field-station-build-guide.pdf) uses a 1.5 mm port and three screws for a separate horn. Skip its rear drill template, carrier plate and OLED steps for this build.

## Parts for one station

| Assembly | What to have ready |
| --- | --- |
| Recorder | Raspberry Pi Zero 2 W with 40-pin header, microSD card with 64-bit Raspberry Pi OS Lite, green Raspberry Pi Codec Zero (SC0366) and a 2 × 20 stacking header for P4 (Samtec TSM-120-01-L-DV) |
| Display | Waveshare 2.13-inch V4 black-and-white e-paper HAT, 250 × 122 pixels. The reference panel uses the Rev 2.1 carrier. |
| Enclosure | Hammond RP1040BFC with clear lid, gasket and four lid screws, printed cradle, printed horn/backplate and an adhesive compatible with the two plastics |
| Microphone | PUI AOM-5024L-HD-R capsule, GORE GAW3342.45.0 acoustic vent, closed-cell adhesive ring (9.2 mm outside, 5.6 mm inside, 0.90 mm thick), Tensility 50-00396 plug, insulated wire and the [R6 microphone adapter](../../outputs/connector-adapters-r6/Mic-adapter-fab.zip) |
| USB | Adafruit 6153 USB-C panel cable, [R6 USB adapter](../../outputs/connector-adapters-r6/USB-adapter-fab.zip), compatible five-contact Micro-B plug, USB cable and 5 V supply. Check plug reach before ordering. |
| Board spacing | Eight 10 mm and four 9 mm M2.5 male/female standoffs. Use four at each level. |
| Glass mount | Two 45 mm M4 female/female posts, two M4 × 10 mm pan-head screws and two 40 mm suction cups with M4 studs |

Gather a drill, calipers, a deburring tool, a soldering iron, flux, magnification and a continuity meter. The [adapter layout drawings](../../outputs/connector-adapters-r6/Adapter-layouts-and-fit.pdf) show both boards. For the original R6 microphone circuit, have a 2.2 kΩ resistor ready.

## 1. Print and test the fit

Open each 3MF link, choose **Download raw file** on GitHub and open the file in your slicer. They contain millimeter geometry only. Keep the scale at **100%**.

| File | How to check it |
| --- | --- |
| [Floor gauge](print/Boss-test.3mf) | Print flat. It should sit around both raised mounting bosses in the empty case and lift out freely. |
| [Standoff gauge](print/Socket-test.3mf) | Check that the threaded stud enters the hole and the hex shoulder sits flat in the pocket. |
| [Cradle](print/Cradle.3mf) | Print flat side down with snug supports at 45°. Clear the end windows and underside of each rail. The cradle replaces the older base plate, washers and floor screws. |
| [R7 backplate and horn](print/Horn-backplate-R7.3mf) | Print flat bonding face down, horn up, without supports. Keep the throat and drain clear. [See the capped mounting holes](backplate.png). |

![Cradle guide showing the four standoff pockets, two case boss seats and split microphone opening](cradle.png)

The cradle was modeled around the earlier OLED board. Trial-fit the actual e-paper board, connector, ribbon and lid before bonding anything. The guide rails must clear the panel and the lid must rest on its gasket without touching the glass.

## 2. Prepare the empty case

1. **Remove all electronics.** Locate the center between the two molded case bosses, 25 mm from each. Drill the **2.0 mm** microphone port through the rear wall. Check that the **2.4 mm** horn throat centers over it.
2. For the [Adafruit 6153](https://www.adafruit.com/product/6153), center an **11.1 mm** hole across the 50 mm short end, 18 mm above the flat outside rear face. Check the nut and cap against the real fitting. Deburr and clear every chip.
3. For the window mount, open two diagonally opposite mounting guides from the flat side of the printed backplate. Drill through the thin skins to clear the M4 screws. Test-fit the posts and check screw engagement before bonding. Leave unused guides closed.
4. Bond the backplate to the outside of the case with the horn drain at the USB end. Keep adhesive clear of the sound path and mounting holes. Follow the adhesive’s cure time.
5. Center the vent on the inside wall and press only its adhesive rim. Fit the foam ring around it. After soldering the capsule leads, seat the microphone with its perforated face toward the vent. Fit the USB-C socket from outside and secure the nut inside before terminating the wires.

![Cross-section of the horn, 2 mm case port, vent, foam ring and microphone inlet](sound-port.png)

## 3. Wire the adapters

Disconnect all power before soldering, checking continuity or moving a board. Identify contacts with a meter. Use the photo for lead routing. It shows two microphone wires, but it does not show the full circuit. The wiring instructions below follow the published R6 drawings.

<p align="center"><a href="inside-the-case.jpg"><img src="inside-the-case.jpg" width="56%" alt="Close-up of two adapter boards beside the Pi and Codec Zero, with insulated wire loops for strain relief"></a></p>

### USB-C to Micro-B

**Check pin length first.** The specified METABEE CS12 plug has short pins that can end inside a 1.6 mm adapter board. For hand soldering, all five pins and both shell tabs must protrude through the board. If they do not, stop and use a compatible longer-pin plug or thinner board. The [two-page USB assembly sheet](usb-adapter.pdf) shows plug orientation, wire loops and meter checks.

| Adafruit 6153 wire | Micro-B destination |
| --- | --- |
| Red, +5 V | Pin 1 |
| White, D− | Pin 2 |
| Blue, D+ | Pin 3 |
| Black, ground | Pin 5 and both shell tabs |
| Green, CC1 and yellow, CC2 | Each on its own isolated pad |

Leave pin 4 open. Loop each insulated wire through the large hole, then return its stripped tip through the matching small pad. Keep the data pair together. With power off, check continuity in both USB-C orientations and rule out shorts between power, ground and the data lines.

### External microphone

For the documented R6 circuit, identify tip (T), ring (R) and sleeve (S) on the loose plug. Connect the capsule case return to S and its signal to T. Connect R to T through the 2.2 kΩ resistor. Verify that resistance before attaching the capsule and check for unintended shorts to S. [Pages 7–9 of the original guide](../../output/pdf/BirdNET-field-station-build-guide.pdf) show the circuit and P4 header. Check the actual microphone lead against its own wiring diagram if you use a different adapter.

## 4. Start the recorder with the screen disconnected

1. Prepare the [ARM64 kit](../../station-lab/README.md#rebuild-the-installation-kit-on-the-prepared-mac) and follow the [Pi setup](../../station-lab/pi-kit/README.md#first-run-on-the-pi). Insert the card while the Pi is disconnected. Align pin 1 of the Codec Zero and Pi headers. Inspect all P4 joints and check continuity to the stacking pins.
2. Fit the microphone plug in the Codec Zero jack. Plug the Micro-B adapter into **USB**, beside mini HDMI. Leave **PWR IN** empty. Use one supply. Test the recorder on the bench with the display detached.
3. Follow the [Codec Zero capture test](../../station-lab/pi-kit/codec-zero/README.md#check-the-external-microphone-with-the-oled-running), skipping the OLED steps. Stop any competing capture process first. Record a recognizable sound near the horn and listen to the result. Then [start BirdNET-Go on the microphone](../../station-lab/pi-kit/codec-zero/README.md#start-birdnet-go-on-the-microphone) and [set up the local dashboard](../../station-lab/pi-kit/README.md#offline-bird-atlas-website). Verify a new recording before adding the screen.
4. Install the [optional e-paper driver](../../station-epaper/README.md#first-installation-on-a-prepared-pi) through its disconnected pin check. The [Codec Zero red LED](https://www.raspberrypi.com/documentation/accessories/audio.html#raspberry-pi-codec-zero) shares GPIO24 with the [panel’s BUSY signal](https://github.com/waveshareteam/e-Paper/blob/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd/epdconfig.py). Leave the LED fitted. **GPIO24, physical pin 18, must be an input before connecting the panel.** GPIO18 is a different pin used for audio.

## 5. Fit the display and seat the stack

1. Shut down and unplug all power. Stack the boards from the case floor upward. At each corner fit a 10 mm foot below the Pi, a 9 mm spacer between Pi and Codec Zero, and a 10 mm post above the Codec. Point the lower studs down.
2. Align the panel’s black 40-pin socket with pin 1 of P4. Seat both rows evenly by pressing at the connector. Leave the white eight-pin connector empty. Check the speaker terminal, jack and ribbon for interference. Keep pressure off the glass.
3. Lower the printed cradle over the two case bosses. Guide the microphone leads through the split collar. With USB-C to your right and the adapter boards facing you, route the microphone pair under the left side and the USB loop under the right.
4. Tip the plug edge slightly down to clear the front rail. Guide all four studs toward their pockets, slide the boards gently toward the plugs, then level and lower the stack. Each hex shoulder should sit flat. If a plug catches or a lead enters a pocket, lift the stack and reroute it.
5. Check the lid fit without tightening it. Reconnect power and finish the [display checks](../../station-epaper/EPAPER.md#check-and-commission-the-driver). Watch for **Listening**, a completed refresh and continued recording. An e-paper image can remain on the screen without power, so confirm the clock advances.

## 6. Close the case and mount it

Power down again. Seat the gasket and tighten the four lid screws evenly. Fit the 45 mm posts on the lid side of the two diagonal flange holes. Insert the screws from the rear. Thread the cups into the posts and check that both rims meet the same plane.

Clean the glass and cup rims. Mount the station with the **display toward the glass, horn facing out and USB-C end down**. Support the cable separately so it cannot pull a cup loose. Check the grip and lid clearance before letting go. The modified enclosure has no verified weather rating. Use a sheltered location where a falling unit cannot cause injury.

Reconnect power. Use [phone setup](../../station-lab/pi-kit/README.md#phone-wi-fi-setup) and open the local address shown on your own station. Check **Status** for active capture. When a bird is saved, play its clip in **Activity** and compare it with the species account in the field guide.
