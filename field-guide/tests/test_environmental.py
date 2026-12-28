"""Verify actual model coverage and the boundary between sounds and bird data."""
import json
from pathlib import Path
import sys
import unittest

GUIDE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(GUIDE))
from environmental import MODEL, SOUNDS, load_entries, load_labels, prose


class EnvironmentalTests(unittest.TestCase):
    def test_exact_model_coverage(self):
        taxonomy=json.loads((GUIDE.parent/'birdnet-go/internal/classifier/data/genus_taxonomy.json').read_text())
        labels=(GUIDE.parent/'birdnet-go/internal/classifier/data/labels/V2.4/BirdNET_GLOBAL_6K_V2.4_Labels_en_us.txt').read_text().splitlines()
        expected={}
        for label in labels:
            scientific,common=label.split('_',1)
            genus=taxonomy['species_index'].get(scientific.lower(),scientific.split()[0]).lower()
            taxon=taxonomy['genera'].get(genus,{})
            if scientific in SOUNDS or taxon.get('class') in ('Amphibia','Insecta','Mammalia'):
                expected[scientific]=common
        entries=load_labels()
        self.assertEqual({b['scientificName']:b['commonName'] for b in entries.values()},expected)
        self.assertEqual(entries['envsiren']['taxonomicClass'],'Sound class')
        for b in entries.values():
            self.assertEqual(b['regions'],['environmental'])
            self.assertIn(b['scientificName']+'_'+b['commonName'],b['aliases'])
        groups=load_entries()
        self.assertEqual(len(groups),22)
        covered=[label['scientificName'] for b in groups.values() for label in b['modelLabels']]
        self.assertEqual(len(covered),len(set(covered)))
        self.assertEqual(set(covered),set(expected))
        self.assertEqual(len(groups['envfrogs']['modelLabels']),40)
        for b in groups.values():
            for label in b['modelLabels']:
                self.assertIn(label['commonName'],b['aliases'])
                self.assertIn(label['scientificName'],b['aliases'])

    def test_non_bird_prose_and_sources(self):
        for b in load_entries().values():
            p=prose(b)
            for key in ('introduction','listening','habitat','behavior','impact','help','impactSource'):
                self.assertTrue(p[key],(b['code'],key))
            self.assertEqual(len(p['introduction']),2)
            self.assertNotEqual(p['introSource'], MODEL)
            for sentence in p['introduction']:
                self.assertNotIn('BirdNET', sentence)
                self.assertNotIn('model label', sentence)
            self.assertTrue(p['impactSource'].startswith('https://'))
            if b['category'] in ('Frogs and toads','Insects'):
                self.assertNotIn(b['scientificName'],SOUNDS)
        self.assertIn('not a routine bird predator',prose(load_entries()['envalouattapigra'])['impact'])


if __name__=='__main__':unittest.main()
