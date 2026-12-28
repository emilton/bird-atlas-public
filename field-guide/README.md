# Bird Atlas

The **Environmental** subset covers all 99 non-bird BirdNET v2.4 labels in **22 articles**, alongside Chicago and Boston. There are 11 sound-class articles, 7 mammal articles, and shared articles for frogs/toads, crickets, katydids and honey bees. Every individual model name remains searchable and opens its shared article; the grouped species lists are collapsed by default. Open [Environmental](dist/index-environmental.html). These are global model labels, not regional occurrence records, and they receive no bird rarity stars. Each article has an illustrated emoji, source links, listening context, bird-impact notes and original Bird Atlas commentary. The human-made racket gets the snark; frogs and insects get a warmer welcome. Mammal accounts distinguish natural ecological roles from disturbance or nest predation. The articles link to Wikipedia as background reading; their editorial prose does not edit or reproduce Wikipedia.

Related animals share illustrated icon families. Environmental articles use real, individually credited reference photos. Gun uses a U.S. Fish and Wildlife Service photograph of waterfowl hunters at sunset, while retaining its fictional plaid duck-hunter emoji. [Artwork preview and generation prompts](../bird-emoji/environmental/) accompany the finished masters. Both 16- and 32-pixel one-bit OLED sizes and their raw bitmaps are generated. No new sound detector or changes to recording/privacy filters are needed.

This offline encyclopedia covers the 421 distinct bird species in the Greater Chicago and Greater Boston BirdNET-Go photo packs. Each article opens with two sourced sentences and numbered citations. On wide screens the article runs beside a right-hand infobox with the photograph, recording, quick facts and related birds. On phones the infobox follows the introduction. Each entry includes Chicago and Boston rarity rows in Quick facts, a separate list of related species, a sourced fun fact immediately after Identification, and a lower-48 range map followed by the worldwide range account. Full references and media licenses appear at the end. Two adjacent opening sentences from the same source share a citation. The atlas includes 420 field recordings. The Long-billed Murrelet entry describes its voice from a published account.

## Open it

Open [the species index](dist/index.html) in a browser. Type a common name, scientific name, family or checklist alias to filter the list as you type. Switching between the [Chicago index](dist/index-chicago.html) and the [Boston index](dist/index-boston.html) keeps the search text. Each regional index also works as an ordinary alphabetical list with JavaScript disabled. Songs, calls and other recorded sounds play from the local files. The recordist's locality appears below each player.

To use the atlas on a Raspberry Pi or another computer, copy [bird-atlas.zip](../output/bird-atlas.zip) there, extract the entire archive and open `bird-atlas/index.html`. The complete folder can also be placed on an existing static web server. Only full-resolution photo links, external references and license links use the internet.

## Use it with BirdNET records

Each species article displays its color emoji just after the common name. Its `emoji` field in `articles.json` points to the same local PNG. The [bird emoji pack](../bird-emoji/README.md) uses matching atlas codes and includes smaller inline icons and monochrome OLED bitmaps. The [standalone ZIP](../output/bird-emoji.zip) can be copied to the station separately.

The atlas is a companion to the BirdNET-Go dashboard. Its HTML files and media use the same species codes as the regional photo packs. For example, the Northern Cardinal article is [species/norcar.html](dist/species/norcar.html). A local link using a scientific name can point to `index.html?species=Cardinalis%20cardinalis`. A unique matching species opens directly. An ambiguous or unknown name brings up the filtered index.

Applications can read [articles.json](dist/articles.json). Its `species` object is keyed by pack code and includes scientific and common names, aliases, regions, article text, sources, seasonal records and paths relative to the atlas root. Seasonal legends give the meaning and scope of the checklist codes. [credits.json](dist/credits.json) uses the same keys for photographer, recordist, license and source details. A missing recording is represented by `null`.

The [guide’s checklist revisions](data/taxonomy-updates.json) apply after the builder matches the two regional packs. The Willet and Marsh Wren articles retain their combined codes and detector labels. Their headings and `taxonomyUpdate.members` list both current species. A historical recording needs independent identification before it can be assigned to either species. Both names for Winter Wren remain searchable. Yellow-breasted Chat now links to other members of Icteridae.

The [seasonal data](data/seasons.json) preserve the 2021 Chicago checklist and the separate Boston Harbor Islands records. For Redpoll, Bird Atlas uses the combined rating from the [Chicago Bird Alliance’s 2024 revision](https://static1.squarespace.com/static/5c55e297d745629395a83510/t/681b7a6aaf130979ce1e146a/1746631274711/CBA%2BChecklist%2B2025.pdf) from January 1 of the PDF’s 2025 edition year. This date is an Atlas convention. The earlier checklist rated Common and Hoary Redpoll separately. In offline JSON, `rarity` contains the latest ratings. For dates before a region’s `rarityRevisions[region].effectiveFrom`, use its `previousValues`.

## Edit and rebuild

Environmental openings are original two-sentence introductions in `environmental.py`: begin with the animal, its habits or the sound itself, using a natural-history or sound reference in `introSource`. Keep detector coverage and uncertainty in the later detection note and Quick facts. The HTML opening citation and offline JSON must name the same source.

In `data/articles.json`, each bird’s `introduction` contains exactly two sourced sentences, each with its source URL. Keep the corresponding credits and licenses in `sources`. Edit identification, habitat and behavior in their own fields and use `fieldSources` to attribute those notes. The build joins the opening sentences into the existing `overview` field in the offline dataset. `data/field-notes.json` adds individually sourced field notes and fun facts. `data/ranges.json` describes the map, coverage and credits for each file in `media/ranges/`. The rarity ratings in Quick facts use the same regional scales as the activity dashboard. Other files in `data/` hold listening notes, regional checklists, measurements and recording metadata. All 421 article photographs in `media/photos/` are credited in `data/article-photos.json` and bundled for offline use. Each photo record includes its Wikimedia Commons or iNaturalist source page, original image, downloaded image, photographer, exact license, original and bundled dimensions, retrieval date and SHA-256 digest. Use `caption` for a locality or geographic form and `captionSource` for the Cornell identification page supporting a comparison. The December 2026 photo review replaced the article thumbnails with new photographs, checking framing as well as resolution. Article photos are standardized at 640 pixels wide, keeping their proportions, and encoded as optimized progressive JPEGs at quality 85. Clicking an article photo opens its full-resolution source in a new tab; normal browsing continues to use the 640-pixel image. Run `python3 -B field-guide/resize_photos.py` with Pillow installed after importing a larger photo; it preserves the input in `output/wiki-photo-masters/` and records the conversion in the photo credits. The Long-billed Murrelet uses a credited photo crop from The Crossley ID Guide. Releases include one current 640-pixel photograph and one range map per species, without legacy thumbnails. Activity cards and shared clips crop that same photograph in the browser using reviewed focal points; no separate cropped image is stored. Full-resolution images remain external source links. Original MP3 files are in `media/audio/`. A new recording needs a matching file, contributor, source page, reuse license and SHA-256 digest in `data/audio.json`. Individual credits and licenses travel with the atlas.

Run these commands from the project root with Python 3.9 or newer. The build and verification run offline.

```sh
python3 -B field-guide/build.py
python3 -B field-guide/verify.py --archive
```

Each of the 420 field recordings also has a small black-and-white spectrogram beside its player, covering the full clip from 0–8 kHz. These PNGs are generated in advance and retain the recording's source attribution. When adding or replacing audio, run `python3 -B field-guide/spectrograms.py` with FFmpeg installed before rebuilding. The generated images in `media/spectrograms/` and `data/spectrograms.json` include source and image checksums; normal builds and verification still work offline without FFmpeg. Hosted embedded mode hides the web spectrograms while retaining the OLED display.

The first command renders the atlas in `field-guide/dist/`. The second checks every local link, verifies media against the supplied checksums, and packages the verified site as `output/bird-atlas.zip`.

The atlas build copies each finished heading portrait from `bird-emoji/web/<code>-256.png`. To rebuild the separate emoji gallery, OLED assets and emoji ZIP from the color masters, run `python3 -B bird-emoji/build_pack.py` from the project root with Pillow installed. The eye coordinates in `bird-emoji/display-eyes.json` use percentages measured from the upper-left of the color canvas.

The index interaction tests open the release pages with local-file URLs. From `field-guide/tests/`, install the test dependency with `npm install`, then run `npm test`. To check an extracted archive, run `npm test -- /path/to/bird-atlas`.

### Regenerate the lower-48 maps

The ordinary atlas build copies the finished JPEGs and runs offline. To redraw them, use a workstation with Fiona, rasterio, Shapely, pyproj, NumPy and Pillow 10.1 or newer. The shared frame is NAD83 / Conus Albers (EPSG:5070), 900 × 560 pixels at 5,600 metres per pixel. The map includes the contiguous states and extends up to 150 km into adjacent U.S. waters for coastal birds. Chicago and Boston are orientation points.

Prepare one input directory with these files.

- Save `National_GAP_Birds_Range_Table.txt` as `birds.txt` from the [USGS CONUS_2001 range collection](https://www.sciencebase.gov/catalog/item/5951527de4b062508e3b1e79). Extract `HUCs_lower48.gdb` from the [matching GAP watershed boundaries](https://www.sciencebase.gov/catalog/item/56d496eee4b015c306f17a42).
- From the [Natural Earth 1:50m vector collection](https://github.com/nvkelso/natural-earth-vector/tree/master/geojson), save `ne_50m_admin_0_countries.geojson`, `ne_50m_admin_0_countries_lakes.geojson` and `ne_50m_admin_1_states_provinces_lines.geojson` as `countries.json`, `land.json` and `states.json`.
- Save the [Marine Regions U.S. exclusive economic zone polygon](https://geo.vliz.be/geoserver/MarineRegions/wfs?service=WFS&version=1.0.0&request=GetFeature&typeName=MarineRegions%3Aeez&outputFormat=application%2Fjson&CQL_FILTER=mrgid%3D8456) as `usa-waters.json`. This boundary is distributed by the Flanders Marine Institute under CC BY 4.0.
- The checked-in `maps/supplemental-layers.zip` contains the reviewed source layers for species outside the USGS coverage. Each layer has an accompanying source record with its original-map calibration or its reporting-cell coordinates, filters and dataset credit.

```sh
python3 field-guide/maps/prepare_gap.py /path/to/map-inputs
python3 field-guide/maps/render.py /path/to/map-inputs
python3 field-guide/build.py
python3 field-guide/verify.py --archive
```

The USGS layer uses known or extant populations, including introduced populations. Its summer and winter categories describe seasonal presence. Migration and passage share a color. A source designation of vagrancy has its own color. For historical taxa that have since been combined, the map takes the union of their distributions. Occurrence maps show the centers of occupied reporting cells, roughly 0.35° longitude by 0.18° latitude, from Cornell eBird data distributed through GBIF. Each article credits the specific evidence used for its map.
