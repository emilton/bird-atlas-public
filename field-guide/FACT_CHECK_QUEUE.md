# Bird Atlas field guide corrections

**Verified in the rebuilt guide · December 13, 2026**

The fact check identified 12 direct corrections and 26 other article changes or reviews. An additional 21 range paragraphs need copy edits. The [feature log](../FEATURE_LOG.md) records the verified archive. The notes below describe the original findings and preserve the supporting evidence.

## Editing notes

- Use the article codes below to edit [introductions and diet notes](data/articles.json), [additional field notes and fun facts](data/field-notes.json) and [range accounts](data/ranges.json). Keep two sourced opening sentences per bird. Update citations and attribution alongside the text.
- Keep original research measurements, diet categories and historical names available. Use the American Robin’s `dietNote` pattern when a species account gives more precise dietary information.
- Keep observations, audio and station settings intact. A guide change alone cannot establish the identity of a recorded bird.

## Correct the text (12)

- [x] **Least Flycatcher** (`leafly`, introduction). Says it nests in Central America in winter. The range paragraph correctly separates the two seasons. Least Flycatchers breed in Canada and the northern United States. They spend winter in Mexico and Central America. [Cornell Lab](https://www.allaboutbirds.org/guide/Least_Flycatcher) · [Winter habitat](https://www.allaboutbirds.org/guide/least_flycatcher/lifehistory)
- [x] **Willow Flycatcher** (`wilfly`, introduction). The wording applies the 1995 federal endangered listing to Willow Flycatchers as a whole. Specify the Southwestern Willow Flycatcher, Empidonax traillii extimus. The 1995 listing covered that subspecies. [U.S. Fish and Wildlife Service](https://www.fws.gov/sites/default/files/federal_register_document/95-4531.pdf)
- [x] **Eastern Warbling Vireo** (`eawvir1`, introduction). The Alaska-to-Mexico breeding description belongs to the former combined Warbling Vireo. Describe breeding in southern Canada and the central and eastern United States. The Alaskan and Mexican breeding populations belong to Western Warbling Vireo. [Cornell on the split](https://www.allaboutbirds.org/news/ebird-taxonomy-update-splits-warbling-vireo-yellow-warbler/) · [Range table](https://americanornithology.org/wp-content/uploads/2025/05/2025-C.pdf#page=25)
- [x] **Northern Yellow Warbler** (`yelwar1`, fun fact). Gives clutch size and incubation time for the Mangrove Yellow Warbler. The comparison has no stated baseline. Use a fact about Northern Yellow Warblers, such as how females sometimes build a new nest layer over cowbird eggs. The two warblers were separated in 2025. [Cornell on the split](https://www.allaboutbirds.org/news/ebird-taxonomy-update-splits-warbling-vireo-yellow-warbler/) · [Nesting](https://www.allaboutbirds.org/guide/yellow_warbler)
- [x] **King Rail** (`kinrai4`, identification). Describes newly downy young as brown. Newly hatched King Rails have black down. Describe older juveniles separately. [Cornell Lab](https://www.allaboutbirds.org/guide/King_Rail/lifehistory)
- [x] **Trumpeter Swan** (`truswa`, identification). The adult description leads into a claim that gray-pink legs are typical. The introduction also repeats the same sentence twice. Adult Trumpeter Swans normally have black legs and a black bill. Identify any description of younger birds by age. Remove the duplicated introduction and replace it with a distinct sourced sentence. [Cornell Lab](https://www.allaboutbirds.org/guide/Trumpeter_Swan/id)
- [x] **Black-headed Grosbeak** (`bkhgro`, identification). Calls the female’s breast white. Females typically have a warm buff or orange wash on the breast. Its intensity varies. [Cornell Lab](https://www.allaboutbirds.org/guide/Black-headed_Grosbeak/id)
- [x] **Kirtland’s Warbler** (`kirwar`, introduction). Calls the area in front of the eye the cheeks and implies that only one other species has a broken eye ring. The lores are between the eye and bill. Look for white crescents above and below the eye and, in males, a dark mark in front. Other warblers also show eye crescents. [Cornell Lab](https://www.allaboutbirds.org/guide/Kirtlands_Warbler/id) · [Another example](https://www.allaboutbirds.org/guide/MacGillivrays_Warbler/id)
- [x] **Cave Swallow** (`cavswa`, habitat). Extends the breeding range to the Pacific coast of South America. Keep the North American and Caribbean breeding localities. The similar swallow of coastal Ecuador and Peru is the Chestnut-collared Swallow, Petrochelidon rufocollaris. [Trust for Avian Systematics](https://www.aviansystematics.org/checklist?viewfamilies=161)
- [x] **Northern Flicker** (`norfli`, introduction). Includes Central America under an earlier classification. Under the current split the mainland breeding range reaches southern Mexico. Treat Guatemalan Flicker separately. Retain the Cuban and Grand Cayman populations. [Cornell checklist](https://www.birds.cornell.edu/clementschecklist/updates-and-corrections-october-2024/) · [Cornell field guide](https://www.allaboutbirds.org/guide/Northern_Flicker)
- [x] **Black-and-white Warbler** (`bawwar`, worldwide range). Places the entire span from the Northwest Territories to the Maritime Provinces in northwestern Canada. Describe the breeding belt across Canada, extending east to the Maritimes. The Maritime Provinces are on the Atlantic coast. [Natural Resources Canada](https://natural-resources.canada.ca/sites/nrcan/files/earthsciences/Atlantic%20Provinces%20Chapter%20-%20Regional%20Perspectives%20Report.pdf#page=7) · [Cornell Lab](https://www.allaboutbirds.org/guide/Black-and-white_Warbler/overview)
- [x] **Semipalmated Sandpiper** (`semsan`, worldwide range). Places the Yucatán Peninsula in southwestern Mexico. Use southeastern Mexico for the Mexican part of the peninsula. Keep the Isthmus of Tehuantepec as a separate locality. [National Autonomous University of Mexico](https://revista.ib.unam.mx/index.php/bio/article/view/5278)

## Add missing context (14)

- [x] **Great Cormorant** (`grecor`, fun fact). Describes birds being unable to swallow fish without mentioning the fishing practice that caused it. Wild cormorants swallow fish. In traditional fishing, people sometimes put a loose ring around a trained bird’s neck to keep it from swallowing larger fish. [Cornell Lab](https://www.allaboutbirds.org/guide/grecor) · [Feeding](https://www.allaboutbirds.org/guide/Great_Cormorant/lifehistory)
- [x] **Brewer’s Blackbird** (`brebla`, identification). Says the eye is bright yellow immediately after describing females. Adult males have yellow eyes. Females usually have dark eyes, although a few have pale ones. [Cornell Lab](https://www.allaboutbirds.org/guide/Brewers_Blackbird/id/)
- [x] **Northern Gannet** (`norgan`, identification). Describes a dark tail and wingtips without specifying age. Adults are white with black outer wing feathers and a white tail. Juveniles are darker and show a white patch near the tail. [Cornell Lab](https://www.allaboutbirds.org/guide/Northern_Gannet/id) · [Adult plumage](https://eurowa.eu/web/wp-content/uploads/2022/05/sulidae.pdf#page=6)
- [x] **Western Sandpiper** (`wessan`, identification). Calls the bill short, a poor rule for separating similar sandpipers. The bill is relatively long for a small sandpiper and often droops toward the tip. Length varies, with females tending to have longer bills. [Cornell Lab](https://www.allaboutbirds.org/guide/Western_Sandpiper/id)
- [x] **Brant** (`brant`, identification). Describes an intermediate belly color as though it applied to every Brant. Brant vary geographically. Atlantic birds have pale bellies, Black Brant are darker, and some other forms are intermediate. [Cornell Lab](https://www.allaboutbirds.org/guide/Brant/id)
- [x] **Tennessee Warbler** (`tenwar`, introduction and identification). Limits breeding to eastern North America and gives an unexplained comparison with a Black-throated Blue Warbler. Describe the breeding range across Canada’s boreal forest. When comparing fall birds, a female Black-throated Blue usually shows a small white wing patch that Tennessee lacks. [Cornell Lab](https://www.allaboutbirds.org/guide/Tennessee_Warbler/overview) · [Comparison](https://www.allaboutbirds.org/guide/Black-throated_Blue_Warbler/species-compare/)
- [x] **Long-tailed Duck** (`lotduc`, worldwide range). The winter list skips the Great Lakes and Atlantic coast, both directly relevant to this guide. Add the Great Lakes and sheltered bays along the Atlantic coast to the winter range. [Cornell Lab](https://www.allaboutbirds.org/guide/Long-tailed_Duck/overview) · [USGS](https://pubs.usgs.gov/of/2019/1142/ofr20191142.pdf#page=35)
- [x] **Whooping Crane** (`whocra`, worldwide range and map). The summary describes only the Canada-to-Texas flock. The historical map omits two current populations. Also describe reintroduced cranes that migrate south from Wisconsin and the resident Louisiana flock. Mark the map as historical beside the legend. [U.S. Fish and Wildlife Service](https://www.fws.gov/press-release/2026-12/whooping-crane-draft-revised-recovery-plan-available)
- [x] **Red Knot** (`redkno`, worldwide range). The breeding list skips the Canadian Arctic. Include the central Canadian Arctic, where the rufa subspecies breeds. [U.S. Fish and Wildlife Service](https://www.fws.gov/species/rufa-red-knot-calidris-canutus-rufa)
- [x] **Blackpoll Warbler** (`bkpwar`, worldwide range). Lists Alaska and Canada as the breeding range. Include high-elevation forests in northern New England, a relevant omission for Boston readers. [Cornell Lab](https://www.allaboutbirds.org/guide/Blackpoll_Warbler/lifehistory)
- [x] **Sandwich Tern** (`santer1`, introduction). Describes only the Old World population. The article’s own range section and Florida recording include American birds. Include breeding colonies along the southeastern United States Atlantic and Gulf coasts under the checklist used by Bird Atlas. [Cornell Lab](https://www.allaboutbirds.org/guide/Sandwich_Tern/overview)
- [x] **European Starling** (`eursta`, worldwide range). The range paragraph covers Eurasia but omits North America. Mention the widespread introduced North American population or label the paragraph as native range. [Cornell Lab](https://www.allaboutbirds.org/guide/european_starling)
- [x] **Monk Parakeet** (`monpar`, worldwide range). The worldwide paragraph covers South America only. Include established colonies in the United States, including Chicago. The habitat section already mentions North American colonies. [University of Chicago](https://news.uchicago.edu/story/escaped-pet-parrots-are-now-naturalized-23-us-states-study-finds)
- [x] **Eurasian Tree Sparrow** (`eutspa`, worldwide range). The worldwide paragraph omits the introduced American population described elsewhere on the page. Mention the established population around St. Louis and in nearby parts of the Midwest. [Cornell Lab](https://www.allaboutbirds.org/guide/Eurasian_Tree_Sparrow/id)

## Resolve conflicting evidence (4)

Check the linked accounts before choosing the final wording. Keep any uncertainty explicit.

- [x] **Brown-headed Cowbird** (`bnhcow`, quick facts). The broad AVONET category translates to mostly land invertebrates. Cornell’s species account describes a mostly seed-based diet. Use a species-specific diet note. Grass and weed seeds and some grain make up most of the diet. Insects make up roughly a quarter. Keep the original research category in the underlying data. [Cornell Lab](https://www.allaboutbirds.org/guide/Brown-headed_Cowbird/lifehistory) · [AVONET](https://doi.org/10.6084/m9.figshare.16586228.v7)
- [x] **White-winged Crossbill** (`whwcro`, quick facts). The general label “Mixed diet” hides a strong specialization. Say that spruce and tamarack seeds are the main foods for much of the year. Other seeds and insects supplement them. [Cornell Lab](https://www.allaboutbirds.org/guide/White-winged_Crossbill/lifehistory) · [AVONET](https://doi.org/10.6084/m9.figshare.16586228.v7)
- [x] **Rock Wren** (`rocwre`, introduction). Claims a switch from weevils to grain in fall and winter. I could not substantiate that seasonal pattern. Use the documented general diet of ground-dwelling insects and spiders, with some seeds and other plant matter, unless a seasonal study supports the stronger claim. [Cornell Lab](https://www.allaboutbirds.org/guide/Rock_Wren/lifehistory/)
- [x] **Anna’s Hummingbird** (`annhum`, worldwide range). Describes breeding from southwestern Alaska. Alaska sightings alone do not establish breeding there. Audubon documents nesting north to British Columbia. Describe Alaska sightings separately unless a source establishes nesting in southwestern Alaska. [Audubon](https://www.audubon.org/field-guide/bird/annas-hummingbird) · [Alaska Fish and Game](https://www.adfg.alaska.gov/index.cfm?adfg=soundswild.main&category=other-birds)

## Clarify the photos (3)

For replacements, update [photo credits](data/article-photos.json), licenses, image hashes and [preview crops](data/preview-crops.json). Check the main article, activity card and shared clip.

- [x] **Mexican Violetear** (`grnvie1`, photograph). The source says the bird may be a Lesser Violetear, Colibri cyanotus. The file lacks a location that could help settle the identification. Use a photograph with a documented locality and identification. The existing photo remains uncertain. [Photograph notes](https://commons.wikimedia.org/wiki/File:GreenVioletear.jpg)
- [x] **Tundra Swan** (`tunswa`, photograph). The text describes a North American bird with little yellow on the bill. The picture shows a Bewick’s Swan photographed in Japan. Caption the Eurasian form and its larger patch of yellow or use a North American photograph. Both forms belong to the same species under this checklist. [Cornell Lab](https://www.allaboutbirds.org/guide/Tundra_Swan/id) · [Photograph](https://commons.wikimedia.org/wiki/File:Cygnus_bewickii_01.jpg)
- [x] **Green-winged Teal** (`gnwtea`, photograph). The photograph is a male of the Eurasian form taken in Taiwan. Label the form or use a regional photo. The Eurasian male has a horizontal white shoulder stripe. The American male has a vertical white stripe near the breast. [Cornell Lab](https://www.allaboutbirds.org/guide/green-winged_teal/id/) · [Photograph](https://commons.wikimedia.org/wiki/File:Eurasian_teal_%28Anas_crecca_crecca%29_male_Qingshui.jpg)

## Update names and checklists (5)

Check the [regional packs](../regional-packs/INSTALL.md) and [guide builder](build.py) together. Keep old article codes, lookup names, detector labels and links working. The guide currently reads family assignments from the bundled taxonomy.

- [x] **Winter Wren** (`winwre3`, scientific name). Uses Troglodytes hiemalis. Cornell now uses Nannus hiemalis. Keep the older name as a search and recording alias. [Cornell 2026](https://www.birds.cornell.edu/clementschecklist/updates-and-corrections-october-2026-page-2/)
- [x] **Yellow-breasted Chat** (`yebcha`, family). Lists Icteriidae. Its account of the 2017 change is historically correct. Update the current family to Icteridae under the 2026 checklist, including the related-bird links. Retain the historical explanation with its date. [Cornell 2026](https://www.birds.cornell.edu/clementschecklist/introduction/updateindex/october-2026/)
- [x] **Willet** (`willet1`, heading). Combines two current species under a single scientific name. The range section already notes a split. Label the account as covering Saltmarsh Willet and Prairie Willet. Leave old detections at the combined level unless independently identified. [Cornell 2026](https://www.birds.cornell.edu/clementschecklist/updates-and-corrections-october-2026/)
- [x] **Marsh Wren** (`marwre`, heading). Combines two current species under a single scientific name. The range section already notes a split. Flag Eastern Marsh Wren and Western Marsh Wren in the heading. Keep the old detection and checklist grouping available. [Cornell 2026](https://www.birds.cornell.edu/clementschecklist/updates-and-corrections-october-2026/)
- [x] **Redpoll** (`redpol1`, chicago rarity). The 2021 checklist separates Common and Hoary Redpoll, so the combined entry has no rating. The 2024 revision rates Redpoll uncommon in winter. Update the checklist as a dated edition so older records remain interpretable. [Chicago Bird Alliance](https://static1.squarespace.com/static/5c55e297d745629395a83510/t/681b7a6aaf130979ce1e146a/1746631274711/CBA%2BChecklist%2B2025.pdf)

Keep the [Chicago revision](https://static1.squarespace.com/static/5c55e297d745629395a83510/t/681b7a6aaf130979ce1e146a/1746631274711/CBA%2BChecklist%2B2025.pdf) distinct from the existing 2021 source in [seasonal data](data/seasons.json). Keep Boston’s Harbor Islands evidence separate. [Rarity tests](tests/test_rarity.py) currently expect Redpoll to be unrated in both regions. Test Chicago’s updated winter rating and preserve the historical and Boston cases.

The revised Chicago checklist also includes European Goldfinch, Lesser Goldfinch, Painted Redstart and Short-tailed Shearwater. Treat adding new articles as a separate coverage decision.

## Range copy edits (21 articles)

Use the description field in [ranges.json](data/ranges.json). Check geographic names against the source before resolving incomplete phrases.

- [x] Change “British Colombia” to “British Columbia” in American Golden-Plover (`amgplo`), Bewick’s Wren (`bewwre`), Brown Creeper (`brncre`), Cinnamon Teal (`cintea`), MacGillivray’s Warbler (`macwar`), Veery (`veery`), Vesper Sparrow (`vesspa`), Wood Duck (`wooduc`).
- [x] Change “Northwestern Territories” to “Northwest Territories” in Ovenbird (`ovenbi1`), Palm Warbler (`palwar`).
- [x] Change “Louiasiana” to “Louisiana” in Bell’s Vireo (`belvir`).
- [x] Change “Caspian Seato” to “Caspian Sea to” in Black-headed Gull (`bkhgul`).
- [x] Change “Guadaloupe” to “Guadeloupe” in Burrowing Owl (`burowl`).
- [x] Change “northernwestern” to “northwestern” in Carolina Wren (`carwre`).
- [x] Change “Mexicon mountains” to “the mountains of Mexico” in Evening Grosbeak (`evegro`).
- [x] Change “soutward” to “southward” in Red-winged Blackbird (`rewbla`).
- [x] Change “Greeater Antilles” to “Greater Antilles” in Turkey Vulture (`turvul`).
- [x] **American Goldfinch** (`amegfi`). Verify and restore the missing locality after “northern” in the Mexico winter range.
- [x] **Blue-winged Warbler** (`buwwar`). Close the parenthesis around the breeding range.
- [x] **American Barn Owl** (`brnowl`). Add the missing space in “Antilles,and”.
- [x] **Ruddy Duck** (`rudduc`). Reconcile the detached Colombia fragment with the preceding range sentence.

## Reproduce the verification

1. Rebuild from source with `python3 -B field-guide/build.py` and refresh the shared archive with `python3 -B field-guide/verify.py --archive`. Both home and Pi website packages consume `output/bird-atlas.zip`.
2. Run `npm run test:guide`, `python3 -B field-guide/tests/test_rarity.py` and `npm test`. Check both regional searches, scientific and legacy names, related birds, seasonal stars and media credits. Compare the revised pages with the offline JSON.
3. Follow the [upgrade guide](../UPGRADING.md) for the release being updated. Record the verified revision in the [feature log](../FEATURE_LOG.md) and leave any unresolved items open.
