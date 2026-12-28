"""Bird-only predicates independent of a recorder model's default taxonomy.

BirdNET v2.4 includes non-avian species and environmental sounds. Some recorder versions assign every
species label the model's default Aves class. Keep those original observations
in the native database while excluding documented non-birds from bird views.
Sources: birdnet-go/doc/wiki/non-bird-species.md and the non-bird GBIF classes
in birdnet-go/internal/classifier/data/genus_taxonomy.json (CC0 taxonomy).
Unknown species retain the existing Aves/unspecified-class behavior.
"""

NON_AVIAN_SPECIES = frozenset("""
acris crepitans
acris gryllus
allonemobius allardi
allonemobius tinnulus
allonemobius walkeri
alouatta pigra
amblycorypha alexanderi
amblycorypha longinicta
amblycorypha oblongifolia
amblycorypha rotundifolia
anaxipha exigua
anaxyrus americanus
anaxyrus canorus
anaxyrus cognatus
anaxyrus fowleri
anaxyrus houstonensis
anaxyrus microscaphus
anaxyrus quercicus
anaxyrus speciosus
anaxyrus terrestris
anaxyrus woodhousii
apis mellifera
atlanticus testaceus
canis latrans
canis lupus
conocephalus brevipennis
conocephalus fasciatus
cyrtoxipha columbiana
dog
dryophytes andersonii
dryophytes arenicolor
dryophytes avivoca
dryophytes chrysoscelis
dryophytes cinereus
dryophytes femoralis
dryophytes gratiosus
dryophytes squirellus
dryophytes versicolor
eleutherodactylus planirostris
engine
environmental
eunemobius carolinus
eunemobius confusus
fireworks
gastrophryne carolinensis
gastrophryne olivacea
gryllus assimilis
gryllus fultoni
gryllus pennsylvanicus
gryllus rubens
gun
incilius valliceps
lithobates catesbeianus
lithobates clamitans
lithobates palustris
lithobates sylvaticus
microcentrum rhombifolium
miogryllus saussurei
neoconocephalus bivocatus
neoconocephalus ensiger
neoconocephalus retusus
neoconocephalus robustus
neonemobius cubensis
noise
odocoileus virginianus
oecanthus celerinictus
oecanthus exclamationis
oecanthus fultoni
oecanthus nigricornis
oecanthus niveus
oecanthus pini
oecanthus quadripunctatus
orchelimum agile
orchelimum concinnum
orchelimum pulchellum
phyllopalpus pulchellus
pseudacris brimleyi
pseudacris clarkii
pseudacris crucifer
pseudacris feriarum
pseudacris nigrita
pseudacris ocularis
pseudacris ornata
pseudacris streckeri
pseudacris triseriata
pterophylla camellifolia
scaphiopus couchii
sciurus carolinensis
scudderia curvicauda
scudderia furcata
scudderia texensis
siren
spea bombifrons
tamias striatus
tamiasciurus hudsonicus
""".strip().splitlines())

# The aliases match the shared activity and OLED queries. Values are static
# scientific names; quote them here rather than changing every caller's args.
NON_AVIAN_FILTER = "lower(l.scientific_name) NOT IN (" + ",".join(
    "'" + name.replace("'", "''") + "'" for name in sorted(NON_AVIAN_SPECIES)
) + ")"
BIRD_SPECIES = "(c.name='Aves' OR c.id IS NULL) AND " + NON_AVIAN_FILTER
