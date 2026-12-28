"""Original, sourced soundscape articles for every non-bird BirdNET v2.4 label.

Environmental is an atlas subset, not a geographical occurrence checklist.
Animal groups share an explicitly labelled family illustration and listening
context; the article never invents species-specific call or range details.
"""
import hashlib
import html
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = 'https://github.com/tphakala/birdnet-go/blob/main/doc/wiki/non-bird-species.md'
NOISE = 'https://www.nps.gov/subjects/sound/effects_wildlife.htm'
DOGS = 'https://www.dnr.sc.gov/wildlife/species/coastalbirds/files/Brochures/ShorebirdFAQ-USFWS.pdf'
FIREWORKS = 'https://www.fws.gov/sites/default/files/documents/508_pipl_guidelinesforfireworks_1.pdf'
PLANTS = 'https://www.allaboutbirds.org/news/attract-birds-gardening-native-plants-insects'
DEER = 'https://www.nps.gov/articles/ecological-threats-plants-animals.htm'
COYOTE = 'https://ipm.ucanr.edu/home-and-landscape/coyote/'
SQUIRREL = 'https://animaldiversity.org/accounts/Sciurus_carolinensis/'
CHIPMUNK = 'https://animaldiversity.org/accounts/Tamias_striatus/'
REDSQUIRREL = 'https://animaldiversity.org/accounts/Tamiasciurus_hudsonicus/'
CC0 = 'https://creativecommons.org/publicdomain/zero/1.0/'

# Definitions are original prose. The jokes are Bird Atlas editorial, not
# quotations from Wikipedia or claims about what a recording has proved.
SOUNDS = {
    'Dog': {
        'wiki': 'Dog', 'tagline': 'A very good dog. A deeply unqualified birdwatcher.',
        'introduction': ['Dogs are familiar companions in homes, yards and parks, often announcing themselves with a bark before they come into view.', 'Their voices range from short woofs to drawn-out whines and howls.'],
        'listening': 'Listen for abrupt barks, repeated woofs or longer canine vocalisations. Distance, echoes and overlapping wildlife can complicate the guess; the label alone does not settle the matter.',
        'habitat': 'Yards, sidewalks, parks and whichever side of the fence is currently experiencing a crisis involving a squirrel.',
        'behavior': 'Frequently announces deliveries, pedestrians and the continued existence of other dogs. None of those events requires the dawn chorus to be interrupted, but the dog has declined to comment.',
        'impact': 'Dogs can flush feeding or resting birds, disturb nests and chase chicks. Repeated disturbance costs birds time and energy even when no bird is caught. The practical problem is proximity and behaviour, not whether the dog has a charming name.',
        'help': 'Keep dogs leashed around wildlife, honour nesting closures and give shorebirds and ground nests plenty of space. “He only wants to play” is not a habitat-management plan.', 'impactSource': DOGS,
    },
    'Engine': {
        'wiki': 'Engine', 'tagline': 'The Lesser-spotted Internal Combustion Nuisance.',
        'introduction': ['Engines power vehicles and machines, adding rumbles, chugs and steady drones to the sounds of roads and neighbourhoods.', 'Their rhythm and pitch change as a motor speeds up, slows down or works under a heavier load.'],
        'listening': 'A rumble, chug, steady drone or changing revs may suggest motor noise. This broad label cannot reliably tell a car from a mower, generator or other machine.',
        'habitat': 'Roads, driveways, construction sites and the exact location where you hoped to hear a warbler.',
        'behavior': 'Turns fuel and/or electricity into useful work, then generously distributes the soundtrack to everyone else. Plumage: none. Consideration: variable.',
        'impact': 'Persistent human-made noise can mask bird communication, change habitat use and interfere with listening for predators or mates. Effects depend on the species, volume, duration and setting; an Engine detection does not measure any of those impacts.',
        'help': 'Avoid unnecessary idling and choose quieter equipment where practical. A parked car need not perform a continuous territorial song.', 'impactSource': NOISE,
    },
    'Environmental': {
        'wiki': 'Soundscape', 'tagline': 'The environment has entered the chat. Specifics remain elusive.',
        'introduction': ['A soundscape is the mixture of sounds around us, from weather and wildlife to passing traffic.', 'Wind in the trees, rain on leaves and distant activity all contribute to the character of a place.'],
        'listening': 'Treat this as an unspecific background-sound classification. Wind, rain and other soundscape activity may be relevant to your listening, but this label does not separately identify or certify them.',
        'habitat': 'Everywhere. A magnificent range map, and an almost completely useless field mark.',
        'behavior': 'Offers the acoustic equivalent of “some stuff happened.” Admirably honest, if not a strong candidate for detective of the year.',
        'impact': 'Human-made sound can disturb birds or mask their calls, but naturally noisy habitat is not automatically damaged habitat. This coarse label cannot tell which situation occurred, much less prove harm.',
        'help': 'Listen to the clip before assigning blame. Reduce avoidable human noise; let weather continue its unpaid work as weather.', 'impactSource': NOISE,
    },
    'Fireworks': {
        'wiki': 'Fireworks', 'tagline': 'A mating display for people with a disposable-income problem.',
        'introduction': ['Fireworks fill the sky with flashes of colour and the air with pops, whistles and rolling bangs.', 'A display can briefly dominate the soundscape, carrying well beyond the people watching it.'],
        'listening': 'Pops, crackling runs, whistles and larger explosive reports can occur in a display. Other sharp noises can resemble them, so check the recording and the context.',
        'habitat': 'Holiday evenings, stadium celebrations and residential streets apparently auditioning for a siege documentary.',
        'behavior': 'Briefly decorates the sky, loudly congratulates itself and leaves the neighbours to handle the aftermath. Birds were not consulted about the seating arrangements.',
        'impact': 'Firework displays can disturb breeding birds, including piping plovers. Launch sites, spectators and falling debris all matter alongside the sound; the bird does not get a calendar invitation explaining that the panic is festive.',
        'help': 'Keep displays away from nesting and roosting areas and follow wildlife-protection guidance for the site. Quiet admiration of the sky remains available at very competitive prices.', 'impactSource': FIREWORKS,
    },
    'Gun': {
        'wiki': 'Gunshot', 'tagline': 'One explosive syllable. Zero contributions to the dawn chorus.',
        'introduction': ['A gunshot is a sudden, sharp report that can carry a long way and return as an echo.', 'Its brief burst of sound stands out against the quieter, continuous sounds of a landscape.'],
        'listening': 'A short, sharp report may carry echoes or appear in a sequence. Fireworks and other impulsive noises can overlap acoustically; this label does not establish a firearm, its type or what happened.',
        'habitat': 'Places where impulsive human noise reaches the microphone. The classifier does not provide an incident report.',
        'behavior': 'Arrives abruptly, dominates the recording and demonstrates that subtlety was not on the agenda.',
        'impact': 'Sudden human-made noise can startle wildlife and disturb feeding or resting birds. A sound prediction alone establishes neither a hunting event nor an injured bird.',
        'help': 'Protect quiet refuges and respect wildlife buffers and seasonal closures. Birds have already mastered flight; surprise flight drills are unnecessary.', 'impactSource': NOISE,
    },
    'Human non-vocal': {
        'wiki': 'Anthropophony', 'tagline': 'Humanity, somehow still interrupting while technically silent.',
        'introduction': ['People add more than voices to a soundscape: footsteps, rustling clothes and everyday movements all have their own sounds.', 'These small traces of activity are often easiest to notice when the surroundings are quiet.'],
        'listening': 'Consider non-speech human activity in the recording, such as movement or handling sounds. These are listening prompts, not an exhaustive published definition of the model’s training examples.',
        'habitat': 'Paths, patios, gardens and immediately beside a microphone someone has forgotten is listening.',
        'behavior': 'Clomps, rustles and generally proves that switching off the conversation is only phase one of being quiet.',
        'impact': 'People and their activity can disturb birds when they approach nests, feeding areas or roosts. A faint incidental sound is not automatically harmful; distance and the birds’ response matter.',
        'help': 'Move quietly, stay back from nests and avoid repeated approaches. There is no bonus species for inspecting every shrub from six inches away.', 'impactSource': NOISE,
    },
    'Human vocal': {
        'wiki': 'Human_voice', 'tagline': 'The species that brought a conference call to a wetland.',
        'introduction': ['The human voice brings conversation, laughter, shouts and song into the soundscape.', 'Voices rise and fall in phrases, sometimes blending into the distance and sometimes carrying above nearby wildlife.'],
        'listening': 'Speech-like vocal activity may be audible, but the label does not tell you what was said. Existing station privacy controls may prevent clips containing human vocal sound from being saved.',
        'habitat': 'Gardens, trails and every scenic overlook where somebody has discovered speakerphone.',
        'behavior': 'Capable of whispering; frequently treats this capability as an optional upgrade. Has yet to produce a territorial song worth a conference-room booking.',
        'impact': 'Human activity and avoidable noise near sensitive areas can disturb birds. Hearing a voice does not demonstrate harm, but crowding a nest while narrating the experience is hardly a conservation triumph.',
        'help': 'Use a quiet voice near wildlife and give birds space. The bird already knows it is a bird; it does not need the running commentary.', 'impactSource': NOISE,
    },
    'Human whistle': {
        'wiki': 'Whistling', 'tagline': 'A bird impression with an unusually disappointing field mark: trousers.',
        'introduction': ['A human whistle is a clear, pitched sound made by shaping a stream of air.', 'A few notes can become a tune, a signal to someone nearby or a surprisingly convincing imitation of a bird.'],
        'listening': 'Clear tones or short tunes can resemble bird calls. Check the clip and the context instead of promoting every convincing whistle to a rare migrant.',
        'habitat': 'Walking routes, backyards and anywhere an amateur songbird has found an audience of exactly themselves.',
        'behavior': 'Rehearses three notes indefinitely, then expects applause from animals with considerably better repertoire management.',
        'impact': 'Repeated imitation or attempts to draw birds close can disturb their behaviour. An incidental whistle is not proof of disturbance, but deliberately provoking responses around a nest adds needless pressure.',
        'help': 'Enjoy listening without trying to recruit the local birds into a duet. Their breeding season is not open-mic night.', 'impactSource': 'https://www.nps.gov/subjects/watchingwildlife/gear.htm',
    },
    'Noise': {
        'wiki': 'Noise', 'tagline': 'An impressively confident identification of “ugh.”',
        'introduction': ['Noise is unwanted sound that can make the things we want to hear harder to pick out.', 'In a recording, a hiss, rumble or clatter may come from the surroundings or from the equipment itself.'],
        'listening': 'Review the original clip for hiss, rumble, distortion or overlapping sound. A Noise prediction alone cannot diagnose wind, a loose cable, microphone overload or any other particular cause.',
        'habitat': 'Potentially any recording, especially the three seconds you most wanted to sound pristine.',
        'behavior': 'Consumes bandwidth, ruins punchlines and contributes absolutely nothing to the life list. A tireless professional.',
        'impact': 'Chronic human-made noise can mask communication and alter bird behaviour. Recorder self-noise is a different problem: it can hide birds from the listener without exposing the birds themselves to that sound.',
        'help': 'Check the recording setup and reduce avoidable noise at its source. Do not blame the habitat for a cable doing a convincing impression of a frying pan.', 'impactSource': NOISE,
    },
    'Power tools': {
        'wiki': 'Power_tool', 'tagline': 'The Greater Crested Weekend Project. Usually heard at 7 a.m.',
        'introduction': ['Power tools bring buzzing, drilling, whining and sawing sounds to gardens, workshops and building sites.', 'Their sound often changes as a blade, bit or other moving part meets the material being worked.'],
        'listening': 'Buzzing, drilling, whining or sawing sounds may suggest powered equipment. Other machinery can sound similar, so the label is not a workshop inventory.',
        'habitat': 'Garages, building sites, hedges and the neighbour who has apparently been sanding the same plank since April.',
        'behavior': 'Converts a small household task into a neighbourhood broadcast. Courtship display involves buying a second tool to solve a problem created by the first.',
        'impact': 'Sustained tool noise can mask bird calls, while nearby work can add disturbance. The recording alone cannot establish vegetation removal or nest damage; those require separate observation.',
        'help': 'Choose quieter tools when practical, keep noisy work brief near sensitive habitat and check vegetation for active nests before cutting. The hedge is somebody’s address.', 'impactSource': NOISE,
    },
    'Siren': {
        'wiki': 'Siren_(alarm)', 'tagline': 'A rising-and-falling call from the Department of Absolutely Not a Bird.',
        'introduction': ['A siren is a loud warning signal designed to draw attention over other sounds.', 'Its sustained wail or repeating rise and fall can carry through a neighbourhood long before the source comes into view.'],
        'listening': 'Listen for sustained wails or repeated rising and falling tones. This category does not identify a particular vehicle, agency or emergency.',
        'habitat': 'Roads and other places where an important human message has to compete with every other human message.',
        'behavior': 'Has excellent carrying power and no indoor voice. Unlike the lawn mower, it may have a rather good reason.',
        'impact': 'Loud human-made sounds can interrupt birds’ acoustic environment. The effect of a passing siren depends on exposure and setting; a single detection is not a measurement of lasting harm.',
        'help': 'Keep unnecessary noise down so essential warnings can remain the exception. The ambulance needs the lane; the leaf blower does not need a residency.', 'impactSource': NOISE,
    },
}

GROUPS = {
    'frog': ('Frogs', 'a frog', 'Many frogs advertise with repeated calls, and a chorus may blend many individuals. Timing, location and call structure matter; this family-level portrait and note do not identify a species by themselves.', 'Wetlands, pond edges and other suitable habitat within the species’ own range; a model label does not establish local occurrence.', 'Calling is part of a living soundscape, not a municipal noise violation. These neighbours brought their own instruments and remembered to make them biodegradable.'),
    'toad': ('Toads and spadefoots', 'a toad or spadefoot', 'Breeding calls can be repeated notes or sustained trills, depending on the species. Compare the actual pattern with the linked species account; a chorus and a motor can both sustain a surprisingly convincing drone.', 'Suitable terrestrial habitat near breeding water within the species’ range. Different species have very different habitat and seasonal requirements.', 'A small amphibian with a remarkably large announcement budget. No amplifier, no extension cable and no strongly worded letter from the neighbours.'),
    'cricket': ('Crickets', 'a cricket', 'Male crickets generally make their calls by rubbing specialised wing surfaces together. Pulse rate and the spacing of notes can help separate species; temperature can change the pace.', 'Vegetation, leaf litter or ground cover appropriate to the species and its range. The scientific name is more useful than assuming every cricket lives in the same lawn.', 'The evening rhythm section. Impressively punctual for a musician carrying the entire instrument on its back.'),
    'treecricket': ('Tree crickets', 'a tree cricket', 'Tree crickets belong to the genus Oecanthus. Their wing-generated calls can form sustained musical trills, and temperature influences calling rate; do not identify the species from pitch alone.', 'Trees, shrubs or other vegetation within the species’ range, with preferences varying among species.', 'A tiny green sound engineer delivering an outdoor concert without asking anybody to download an app.'),
    'katydid': ('Katydids', 'a katydid', 'Katydids make wing-generated songs that may include ticks, rattles, buzzes or repeated phrases. The exact pattern differs among species; compare a recording with a reliable species account.', 'Vegetation suitable for the particular species, from grassy cover to shrubs and trees. This group note is not a local range claim.', 'The leaf section of the orchestra: camouflage by day, enthusiastic percussion after hours. A leaf with a side hustle.'),
    'bee': ('Bees', 'a honey bee', 'Honey bee flight can make a buzzing sound. A broad insect buzz is not unique to this species, so nearby visual evidence and recording context are useful checks.', 'Flowering vegetation and colonies within the species’ range, including managed hives.', 'A flying delivery service for pollen. Has a more convincing business model than most things making this much noise.'),
}

MAMMALS = {
    'Canis latrans': ('coyote', 'A fox-sized public-relations problem with a very effective rodent-control department.', 'Yips, howls and other canine calls can carry across a neighbourhood; dogs and other canids can confuse an automated guess.', 'Coyotes can take birds, but they also consume rodents, rabbits, fruit and other foods. A coyote detection is not evidence that birds are being attacked; its ecological role is broader than “villain with excellent ears.”', COYOTE, 'Keep food waste and pet food secured, give wildlife space and leave natural predator management to the ecosystem.'),
    'Canis lupus': ('gray wolf', 'A serious predator whose reputation has spent centuries being edited by sheep.', 'A carrying howl is familiar, but the model label alone cannot distinguish every canine call or verify a wolf near the station.', 'Wolves can eat birds, but their diet and wider ecological effects vary with place and prey. Calling every wolf bad for birds would be a fairy tale with poor citations.', 'https://animaldiversity.org/accounts/Canis_lupus/', 'Check the recording carefully and consider the species’ actual range before awarding the backyard a wolf. Respect large wildlife from a distance.'),
    'Odocoileus virginianus': ('white-tailed deer', 'Four legs, enormous ears and a landscaping contract nobody signed.', 'Deer make several vocal and non-vocal sounds. This label needs recording context; a large animal near a microphone is not automatically this species.', 'At high densities, deer can overbrowse the forest understory and reduce cover and food resources used by birds. The problem is excessive browsing pressure, not one deer politely eating a leaf.', DEER, 'Support diverse native vegetation and protect regenerating plants where browsing is intense. The understory is a nursery, not an unlimited salad bar.'),
    'Sciurus carolinensis': ('eastern gray squirrel', 'The feeder’s unauthorised procurement department.', 'Squirrels can produce repeated alarm notes and scolding calls. Check the sound pattern rather than relying on the fluffy icon to settle a species identification.', 'Gray squirrels mostly eat plant foods but can also take bird eggs and nestlings. Feeder theft is irritating; nest predation is the part the birds might mention in a less diplomatic review.', SQUIRREL, 'Keep feeders clean, manage spilled seed and leave natural nest sites and cover intact. A feeder baffle is a boundary, not a declaration of war.'),
    'Tamias striatus': ('eastern chipmunk', 'Pocket-sized, stripe-equipped and much too interested in the neighbourhood inventory.', 'Repeated chips or other alarm calls can be conspicuous. Small-mammal calls overlap, so use the recording and surrounding evidence to check the label.', 'Eastern chipmunks eat a varied diet that can include bird eggs. This is a possible natural predator, not proof that a nest was raided whenever a chipmunk clears its throat.', CHIPMUNK, 'Avoid leaving piles of seed that concentrate rodents beside nesting cover, and preserve habitat complexity. The solution is sensible housekeeping, not a cartoon feud.'),
    'Tamiasciurus hudsonicus': ('red squirrel', 'A territorial complaint letter wearing a magnificent tail.', 'Chattering and other sharp calls may be conspicuous, but the label still needs a recording check against similar small mammals.', 'Red squirrels eat seeds and other foods and can also take bird eggs or young. Their natural role is more complicated than feeder etiquette, although their bedside manner does not help the defence.', REDSQUIRREL, 'Keep feeding areas tidy and preserve varied cover. Do not turn one detected scolding into an unsupported account of a nest disaster.'),
    'Alouatta pigra': ('Mexican black howler monkey', 'If this is your Chicago garden, the field trip has become significantly more ambitious.', 'Howler monkeys are known for loud carrying calls. A match far outside the species’ native range should prompt a careful check for playback or another sound.', 'This is chiefly a leaf- and fruit-eating primate, not a routine bird predator. Its presence in the model is not evidence of local bird harm; habitat loss is a much more defensible subject for our outrage.', 'https://animaldiversity.org/accounts/Alouatta_pigra/', 'Protect intact habitat and check implausible detections. No, the neighbour’s snowblower has not established a breeding troop.'),
}


# Original introductions based on the linked natural-history accounts.
ANIMAL_INTRODUCTIONS = {
    'Canis latrans': [
        'The Coyote is an adaptable wild canine found in forests, grasslands, farmland and cities across much of North America.',
        'Its yips and howls can carry across a neighbourhood, even when the animal itself stays out of sight.',
    ],
    'Canis lupus': [
        'The Gray Wolf is a large wild canine that lives and hunts in close-knit packs.',
        'Its carrying howls help pack members find one another and signal their presence to neighbouring wolves.',
    ],
    'Odocoileus virginianus': [
        'The White-tailed Deer is a familiar browser of woodlands, brushy cover and field edges.',
        'When alarmed, it may bound away with its tail raised, showing the bright white underside that gives it its name.',
    ],
    'Sciurus carolinensis': [
        'The Eastern Gray Squirrel is a bushy-tailed tree squirrel at home in woodlands, parks and leafy neighbourhoods.',
        'It searches for nuts and seeds on the ground and stores food to recover later.',
    ],
    'Tamias striatus': [
        'The Eastern Chipmunk is a small, striped woodland rodent with roomy cheek pouches.',
        'It carries seeds and nuts back to hidden stores, often disappearing into a burrow with its cheeks full.',
    ],
    'Tamiasciurus hudsonicus': [
        'The Red Squirrel is a small, lively tree squirrel with a reddish back and a pale belly.',
        'It gathers and stores seeds and cones, defending its patch of woodland with sharp, chattering calls.',
    ],
    'Alouatta pigra': [
        'The Mexican Black Howler Monkey is a dark-furred primate that spends much of its life in tropical forest treetops.',
        'Its deep, far-carrying calls are a striking accompaniment to a life spent feeding on leaves and fruit.',
    ],
    'Apis mellifera': [
        'The Honey Bee is a social insect whose workers visit flowers to gather nectar and pollen.',
        'Back at the colony, bees store food in wax combs and work together to care for their young.',
    ],
}


def load_labels():
    """Load all 99 model labels, independently of the browsable article groups."""
    data = json.loads((HERE/'data/environmental.json').read_text())
    entries = {}
    for item in data['entries']:
        b=dict(item, regions=['environmental'], kind='environmental', checklistAliases=set(), regionalEvidence={})
        scientific=b['scientificName']
        b['aliases']={scientific,b['commonName'],scientific+'_'+b['commonName'],b['category'],'Environmental'}
        b['familyCommon']=b['category']
        if scientific in SOUNDS:
            b['wikipedia']='https://en.wikipedia.org/wiki/'+SOUNDS[scientific]['wiki']
        entries[b['code']]=b
    if len(entries)!=99 or len({b['scientificName'] for b in entries.values()})!=99:
        raise ValueError('Expected all 99 distinct non-bird BirdNET v2.4 labels')
    # A word such as Siren can also be a genus. Explicit sound names take
    # precedence over the taxonomy's generic genus lookup.
    if {b['scientificName'] for b in entries.values() if b['taxonomicClass']=='Sound class'} != set(SOUNDS):
        raise ValueError('Environmental sound classes differ from the model')
    return entries


def load_entries():
    """Group related wildlife labels into 22 browsable Environmental articles."""
    labels=load_labels()
    groups={
        'frogs':dict(code='envfrogs',commonName='Frogs and Toads',scientificName='Anura',icon='frog',
                     wikipedia='https://en.wikipedia.org/wiki/Frog',photoCode='envlithobatescatesbeianus'),
        'crickets':dict(code='envcrickets',commonName='Crickets',scientificName='Grylloidea',icon='cricket',
                        wikipedia='https://en.wikipedia.org/wiki/Cricket_(insect)',photoCode='envgrylluspennsylvanicus'),
        'katydids':dict(code='envkatydids',commonName='Katydids',scientificName='Tettigoniidae',icon='katydid',
                        wikipedia='https://en.wikipedia.org/wiki/Tettigoniidae',photoCode='envamblycoryphaoblongifolia'),
    }
    buckets={key:[] for key in groups}
    result={}
    for code,b in labels.items():
        group=('frogs' if b['category']=='Frogs and toads' else
               'crickets' if b['icon'] in ('cricket','treecricket') else
               'katydids' if b['icon']=='katydid' else None)
        if group:buckets[group].append(b)
        else:result[code]=dict(b,modelLabels=[{'commonName':b['commonName'],'scientificName':b['scientificName']}])
    for key,settings in groups.items():
        members=buckets[key]
        b=dict(members[0],**settings)
        b.update(isGroup=True,aliases={alias for member in members for alias in member['aliases']},
                 family='',order='Anura' if key=='frogs' else 'Orthoptera',
                 modelLabels=[{'commonName':m['commonName'],'scientificName':m['scientificName']} for m in members])
        b['aliases'].update((b['commonName'],b['scientificName']))
        result[b['code']]=b
    if len(result)!=22 or sum(len(b['modelLabels']) for b in result.values())!=99:
        raise ValueError('Expected 22 Environmental articles covering all 99 model labels')
    return dict(sorted(result.items(),key=lambda item:item[1]['commonName'].casefold()))


def prose(b):
    """Return original editorial and evidence-linked ecological context."""
    name=b['scientificName']; common=b['commonName']
    if b.get('isGroup'):
        _,_,listening,habitat,behavior=GROUPS[b['icon']]
        listening=listening.replace('this family-level portrait and note','this group-level illustration and note')
        tagline=behavior
        if b['icon']=='frog':
            intro=['Frogs and toads are familiar voices around ponds and wetlands, where many species gather to breed.', 'Their choruses range from deep croaks and rattling trills to the high peeps of tiny tree frogs.']
            impact='Frogs and toads belong to wetland food webs as predators and prey. Their chorus is part of a living habitat, not a reason to blame amphibians for human noise pollution.'
            help_text='Protect breeding water and surrounding cover, avoid unnecessary pesticides and enjoy the chorus from a respectful distance. The amphibian section has passed its vibe check.'
            source='https://en.wikipedia.org/wiki/Frog'
            behavior='For many species, a breeding chorus brings calling males together near water. Activity and calling seasons differ among the included labels, so the rhythm and local setting matter more than a green face in a thumbnail.'
        else:
            intro=(['Katydids are long-antennaed insects whose ticks, rattles and buzzing songs are familiar sounds of warm evenings.', 'Many blend into the vegetation with leaf-like bodies and wings, making the singer harder to find than to hear.'] if b['icon']=='katydid' else
                   ['Crickets are small, long-antennaed insects whose chirps and trills fill many evening soundscapes.', 'Most males make their songs by rubbing their forewings together to attract mates and communicate with rivals.'])
            impact='Insects help sustain the food webs used by birds. A busy chorus is no reason to reach for pesticide; native planting and varied vegetation support the invertebrates many birds need.'
            help_text='Grow suitable native plants, keep some leaf litter and reduce unnecessary pesticides. The band is welcome, even if the birds regard some members as catering.'
            source=PLANTS
            behavior=('Many katydids blend into vegetation with leaf-like bodies and wings. Their musical styles differ much more than the family resemblance might suggest.' if b['icon']=='katydid' else
                      'Ground cover, grassy patches and shrubs can host different singers. A recording’s rhythm and timing are more informative than how thoroughly the chorus has taken over dinner.')
        return dict(tagline=tagline,introduction=intro,introSource=b['wikipedia'],listening=listening,
                    habitat=habitat,behavior=behavior,impact=impact,help=help_text,impactSource=source)
    if name in SOUNDS:
        return dict(SOUNDS[name], introSource=b['wikipedia'])
    if name in MAMMALS:
        animal,quip,listening,impact,source,help_text=MAMMALS[name]
        return dict(tagline=quip, introduction=ANIMAL_INTRODUCTIONS[name], introSource='https://animaldiversity.org/accounts/'+name.replace(' ','_')+'/',
                    listening=listening, habitat='Use the linked species account for its distribution and habitat. This global model subset is not a Chicago or Boston occurrence checklist.',
                    behavior=quip+' Its place in the ecosystem deserves a more serious review than its comic billing here.', impact=impact, help=help_text,impactSource=source)
    group,animal,listening,habitat,behavior=GROUPS[b['icon']]
    if b['taxonomicClass']=='Amphibia':
        impact='Frogs and toads are part of the wetland food web, as predators and prey. Their calls belong in the soundscape; sharing a frequency band with birds does not make them a human noise-pollution problem.'
        help_text='Keep breeding waters and surrounding cover healthy, avoid unnecessary pesticide use and enjoy the chorus from a respectful distance. The amphibian section has passed its vibe check.'
        source='https://en.wikipedia.org/wiki/Frog'
    else:
        impact='Insects are an important part of food webs used by birds. A busy insect chorus is no reason to reach for pesticide; bird-friendly planting supports the invertebrates that many birds need.'
        help_text='Grow suitable native plants, retain some leaf litter and reduce unnecessary pesticide use. The band is welcome; the birds may still regard some members as catering.'
        source=PLANTS
    return dict(tagline=behavior, introduction=ANIMAL_INTRODUCTIONS.get(name, [f'The {common} is {animal}.', listening.split('. ',1)[0]+'.']), introSource=b['wikipedia'],
                listening=listening,habitat=habitat,behavior=behavior,impact=impact,help=help_text,impactSource=source)


def write_entries(entries, dist, emoji, catalog, sheet, species_name, citations):
    """Write articles and schema-compatible data without inventing bird fields."""
    esc=html.escape
    records={};credits={}
    photos=json.loads((HERE/'data/environmental-photos.json').read_text())
    if not {b.get('photoCode',code) for code,b in entries.items()} <= photos.keys():
        raise ValueError('Every article needs its selected reference photograph')
    for code,b in entries.items():
        p=prose(b);refs=citations([])
        opening=refs.add(p['introSource'],'Natural history and sound · '+b['commonName'],
                         credit='Background for the original Bird Atlas introduction; not a quotation.')
        intro=' '.join(esc(text) for text in p['introduction'])+opening
        icon=f'species/emoji/{code}.png';small=f'species/emoji/{code}-32.png'
        for size,target in ((256,icon),(32,small)):
            shutil.copyfile(emoji/f'{code}-{size}.png',dist/target)
        wiki=refs.add(b['wikipedia'],'Wikipedia · '+b['commonName'],credit='Linked background reading. Article prose and jokes are original Bird Atlas editorial, not Wikipedia quotations.')
        image_ref=refs.add(CC0,'Environmental emoji artwork · CC0',credit='Bird Atlas, created with the built-in image generator. Shared icon family: '+b['icon']+'.')
        photo_code=b.get('photoCode',code)
        photo=photos.get(photo_code)
        original=HERE/'media/environmental'/f'{photo_code}.jpg'
        if hashlib.sha256(original.read_bytes()).hexdigest()!=photo['sha256']:
            raise ValueError('Environmental photograph checksum differs: '+code)
        photo_path=f'species/images/{code}-{photo["sha256"][:16]}.jpg'
        shutil.copyfile(original,dist/photo_path)
        photo_ref=refs.add(photo['photoURL'],'Reference photograph · '+b['commonName'],
                          credit=photo.get('attribution') or 'Photograph by '+photo['authorName']+'. Via '+photo['provider']+'.',
                          license=photo['licenseName'],licenseUrl=photo['licenseURL'])
        representative='Representative example of the sound source. ' if photo.get('representative') else ''
        if b.get('isGroup'):representative=photo['subject']+' · '+representative
        figure=(f'<figure><a class="photo-link" href="{esc(photo["originalURL"])}" target="_blank" rel="noopener noreferrer" '
                f'aria-label="Open source photograph of {esc(b["commonName"])} (opens in a new tab)">'
                f'<img src="images/{Path(photo_path).name}" width="{photo["width"]}" height="{photo["height"]}" '
                f'alt="{esc(photo["subject"])} reference photograph"></a>'
                f'<figcaption class="photo-note">{representative}Photo by {esc(photo["authorName"])}{photo_ref}</figcaption></figure>')
        photo_credit={'path':photo_path,'photographer':photo['authorName'],'provider':photo['provider'],
                      'licenseAsListed':photo['licenseName'],'licenseURL':photo['licenseURL'],'source':photo['photoURL'],
                      'originalURL':photo['originalURL'],'width':photo['width'],'height':photo['height'],
                      'sha256':photo['sha256']}
        facts=[('Subset','Environmental'),('Category',b['category']),('Model','BirdNET v2.4'),
               ('Supported labels',str(len(b['modelLabels']))) if b.get('isGroup') else ('Model label',b['scientificName']),('Bird rarity','Not applicable')]
        if b['taxonomicClass']!='Sound class' and not b.get('isGroup'):facts.insert(2,('Family',b['family']))
        fact_html=''.join(f'<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>' for k,v in facts)
        related=[other for other in entries.values() if other['category']==b['category'] and other['code']!=code][:3]
        if not related:
            related=[other for other in entries.values() if other['code']!=code and (other.get('isGroup') or other['icon']=='bee')][:3]
        relatives=''.join(f'<li><a href="{o["code"]}.html">{esc(o["commonName"])}</a></li>' for o in related)
        panel=(f'<aside class="panel" aria-label="Reference image and quick facts">{figure}'
               f'<section class="panel-block" id="quick-facts"><h2>Quick facts</h2><dl>{fact_html}</dl>'
               f'<p class="photo-note">Illustrated emoji · {esc(b["icon"])}{image_ref}</p></section>'
               f'<section class="panel-block" id="related"><h2>More Environmental entries</h2><ul>{relatives}</ul></section></aside>')
        impact=refs.add(p['impactSource'],'Birds and soundscape · '+b['commonName'])
        # Broad group notes explicitly avoid pretending that a generic listening
        # paragraph supplies species-specific call or geographical evidence.
        listening_source=refs.add(b['wikipedia'],'Wikipedia · '+b['commonName'])
        sections=[('identification','What did the microphone hear?',esc(p['listening'])+listening_source),
                  ('fun-fact','The bird’s review',esc(p['tagline'])),
                  ('habitat','Where you might hear it',esc(p['habitat'])+wiki),
                  ('behavior','Natural history, with commentary',esc(p['behavior'])),
                  ('bird-impact','How it affects birds',esc(p['impact'])+impact),
                  ('help-birds','Be a better neighbour',esc(p['help'])),
                  ('detection-note','About this detection', 'A model prediction is a lead to check by listening, not a confirmed sighting or a measurement of harm. Environmental contains all supported non-bird labels, including species outside Chicago and Boston. Existing privacy filters and bird-count rules still apply.'+refs.add(MODEL,'BirdNET-Go · Non-bird labels in BirdNET v2.4'))]
        if b.get('isGroup'):
            members=''.join(f'<li>{esc(m["commonName"])} <i>{esc(m["scientificName"])}</i></li>' for m in b['modelLabels'])
            details=f'<details><summary>Show the {len(b["modelLabels"])} supported model labels</summary><ul>{members}</ul></details>'
            sections.insert(-1,('model-labels','Included labels',details))
        body=''.join(f'<section id="{key}"><h2>{title}</h2>'+
                     (text if key=='model-labels' else f'<p>{text}</p>')+'</section>' for key,title,text in sections)
        body+='<section id="references"><h2>References</h2>'+refs.render()+'</section>'
        toc='<nav class="toc" aria-label="On this page"><p>On this page</p><ul>'+''.join(f'<li><a href="#{k}">{t}</a></li>' for k,t,_ in sections)+'<li><a href="#references">References</a></li></ul></nav>'
        subtitle=b['scientificName'] if b['taxonomicClass']!='Sound class' else 'Environmental sound class · not a bird'
        title=(f'<nav class="crumb" aria-label="Breadcrumb"><a href="../index.html">Index</a> <span class="sep">/</span> <a href="../index-environmental.html">Environmental</a></nav>'
               f'<div class="article-title"><h1>{species_name(b,heading=True)}</h1><p class="binomial">{esc(subtitle)}</p></div>')
        content=title+f'<article class="article-grid environmental-entry">{toc}<div class="article-copy"><div class="lead" id="overview"><p>{intro}</p></div>{panel}<div class="entry">{body}</div></div></article>'
        (dist/'species'/f'{code}.html').write_text(sheet(b['commonName'],content,'../',catalog,' '.join(p['introduction'])))
        intro_records=[{'text':text,'source':p['introSource']} for text in p['introduction']]
        records[code]={**{k:b[k] for k in ('commonName','scientificName','family','familyCommon','order','regions','kind','category','taxonomicClass')},
                       'aliases':sorted(b['aliases']), 'article':f'species/{code}.html','overview':' '.join(p['introduction']),
                       'modelLabels':b['modelLabels'],'isGroup':b.get('isGroup',False),
                       'introduction':intro_records,'identification':p['listening'],'habitat':p['habitat'],'behavior':p['behavior'],
                       'birdImpact':p['impact'],'helpBirds':p['help'],'editorial':p['tagline'],
                       'photo':photo_path,'illustration':False,'referencePhoto':photo,'iconFamily':b['icon'],'emoji':icon,'emojiSmall':small,
                       'recording':None,'spectrogram':None,'traits':None,'nativeRange':None,'rarity':None,
                       'seasonalRecords':[],'sources':list(refs.sources.values())}
        credits[code]={'name':b['commonName'],'photo':photo_credit,
                       'illustration':False,'emojiSource':CC0,'iconFamily':b['icon'],'audio':None,'spectrogram':None,'nativeRange':None,
                       'textSources':list(refs.sources.values())}
    return records,credits
