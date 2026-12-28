"""Collect credited Wikimedia reference photographs for Environmental articles.

This is an authoring step, not part of the offline build. Keep downloaded inputs
and API evidence under output/; publish only normalized photographs and credits.
"""
import concurrent.futures
import hashlib
from html import unescape
import io
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
CACHE=ROOT/'output/environmental-photo-cache'
DEST=HERE/'media/environmental'
UA='BirdAtlas/1.0 (personal offline natural-history field guide)'
TOPICS={'Dog':'Dog','Engine':'Small engine','Environmental':'Rain',
        'Fireworks':'Fireworks','Gun':'Waterfowl hunting','Human non-vocal':'Walking',
        'Human vocal':'Conversation','Human whistle':'Whistling','Noise':'Noise pollution',
        'Power tools':'Drill','Siren':'Emergency vehicle lighting'}


def get(url):
    key=hashlib.sha256(url.encode()).hexdigest()
    path=CACHE/key
    if path.exists():return path.read_bytes()
    for attempt in range(5):
        try:
            with urlopen(Request(url,headers={'User-Agent':UA}),timeout=30) as response:data=response.read()
            path.write_bytes(data)
            return data
        except HTTPError as error:
            if error.code not in (429,502,503,504) or attempt==4:raise
            time.sleep(min(20,3*(attempt+1)))


def api(host,**params):
    return json.loads(get('https://'+host+'/w/api.php?'+urlencode({'action':'query','format':'json',**params})))


def plain(value):
    return ' '.join(unescape(re.sub('<[^>]+>',' ',value or '')).split())


def pages_for(entries):
    found={}
    titles={b['code']:TOPICS.get(b['scientificName'],b['scientificName']) for b in entries}
    for start in range(0,len(entries),40):
        group=entries[start:start+40]
        data=api('en.wikipedia.org',prop='pageimages',piprop='name|original',redirects='1',titles='|'.join(titles[b['code']] for b in group))['query']
        redirects={v['from']:v['to'] for v in data.get('normalized',[])+data.get('redirects',[])}
        pages={page['title']:page for page in data['pages'].values()}
        for b in group:
            title=titles[b['code']]
            for _ in range(5):title=redirects.get(title,title)
            p=pages.get(title,{})
            name=p.get('pageimage')
            if name and name.lower().endswith(('.jpg','.jpeg','.png')):found[b['code']]=name
    return found


def infos(names):
    found={}
    for start in range(0,len(names),30):
        data=api('commons.wikimedia.org',prop='imageinfo',iiprop='url|size|extmetadata',iiurlwidth='960',titles='|'.join('File:'+n for n in names[start:start+30]))
        for page in data.get('query',{}).get('pages',{}).values():
            if page.get('imageinfo'):found[page['title'][5:].replace('_',' ')]=page['imageinfo'][0]
    return found


def search(b):
    name=TOPICS.get(b['scientificName'],b['scientificName'])
    # Exact scientific words keep a rare insect from silently getting a photo
    # of a more familiar relative. Review sheets provide the final visual check.
    data=api('commons.wikimedia.org',generator='search',gsrsearch='"'+name+'" filetype:bitmap',gsrnamespace='6',gsrlimit='8',prop='imageinfo',iiprop='url|size|extmetadata',iiurlwidth='960')
    candidates=[]
    for p in data.get('query',{}).get('pages',{}).values():
        if any(word in p['title'].lower() for word in ('annual report','journal','bulletin','biodiversity','catalogue','encyclop','textbook','proceedings')):
            continue
        for info in p.get('imageinfo',[]):
            if valid(info):candidates.append((p['title'][5:],info))
    def score(pair):
        title,info=pair
        ratio=info['width']/info['height']
        normalized=title.lower().replace('_',' ')
        return (name.lower() in normalized,
                not any(v in normalized for v in ('map','distribution','range','diagram','logo','icon','skeleton','drawing')),
                min(info['width'],1600)>=900,.65<=ratio<=2.0, min(info['width']*info['height'],6000000))
    return max(candidates,key=score) if candidates else None


def valid(info):
    meta=info.get('extmetadata',{})
    license=plain(meta.get('LicenseShortName',{}).get('value',''))
    return (info.get('width',0)>=400 and info.get('height',0)>=250
            and urlsplit(info['url']).path.lower().endswith(('.jpg','.jpeg','.png'))
            and (license.startswith('CC') or 'public domain' in license.lower()))


def download(b,name,info):
    from PIL import Image
    url=info['url'] if info['width']<=960 else (info.get('thumburl') or info['url'])
    # The source API adds tracking parameters even to unscaled originals;
    # request the canonical image URL and retain canonical source links.
    url=url.split('?',1)[0]
    data=get(url)
    with Image.open(io.BytesIO(data)) as original:
        image=original.convert('RGB')
        if image.width>640:image=image.resize((640,round(image.height*640/image.width)),Image.Resampling.LANCZOS)
        path=DEST/(b['code']+'.jpg')
        image.save(path,quality=90,optimize=True,progressive=True)
        width,height=image.size
    meta=info['extmetadata']
    def value(key):return plain(meta.get(key,{}).get('value',''))
    license_url=value('LicenseUrl')
    if license_url.startswith('//'):license_url='https:'+license_url
    if not license_url and 'public domain' in value('LicenseShortName').lower():license_url='https://commons.wikimedia.org/wiki/Commons:Public_domain'
    if not license_url:raise ValueError('Missing license URL for '+name)
    return {'subject':b['commonName'],'scientificName':b['scientificName'],'sourceTitle':name,
            'provider':'Wikimedia Commons','photoURL':info['descriptionurl'],'originalURL':info['url'],
            'imageURL':url,'authorName':value('Artist') or value('Attribution') or 'See source file credits',
            'licenseName':value('LicenseShortName'),'licenseCode':value('LicenseShortName'),'licenseURL':license_url,
            'sourceWidth':info['width'],'sourceHeight':info['height'],'width':width,'height':height,
            'description':value('ImageDescription'),'retrievedAt':'2026-12-09',
            'inputSHA256':hashlib.sha256(data).hexdigest(),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'processing':'Resized to at most 640 pixels wide; JPEG quality 90. No generative changes.',
            'representative':b['category']=='Sound classes'}


def naturalist(b):
    """Use a licensed, taxon-selected photo for an exact scientific name."""
    from PIL import Image
    data=json.loads(get('https://api.inaturalist.org/v1/taxa?'+urlencode({'q':b['scientificName'],'per_page':5})))
    taxon=next((t for t in data['results'] if t['name'].casefold()==b['scientificName'].casefold()),None)
    photo=(taxon or {}).get('default_photo')
    licenses=('cc0','cc-by','cc-by-sa','cc-by-nc','cc-by-nc-sa')
    if taxon and (not photo or photo.get('license_code') not in licenses):
        observations=json.loads(get('https://api.inaturalist.org/v1/observations?'+urlencode({
            'taxon_id':taxon['id'],'photos':'true','photo_license':','.join(licenses),
            'quality_grade':'research','order_by':'votes','per_page':8})))
        options=[p for o in observations.get('results',[]) for p in o.get('photos',[])
                 if p.get('license_code') in licenses and (p.get('original_dimensions') or {}).get('width',0)>=640]
        photo=options[0] if options else None
    if not taxon or not photo or photo.get('license_code') not in licenses:
        raise ValueError('No openly licensed exact-taxon iNaturalist photo')
    url=photo['url'].replace('/square.','/large.')
    pixels=get(url)
    with Image.open(io.BytesIO(pixels)) as source:
        image=source.convert('RGB')
        if image.width>640:image=image.resize((640,round(image.height*640/image.width)),Image.Resampling.LANCZOS)
        path=DEST/(b['code']+'.jpg')
        image.save(path,quality=90,optimize=True,progressive=True)
        width,height=image.size
    photo_url='https://www.inaturalist.org/photos/'+str(photo['id'])
    license='CC0' if photo['license_code']=='cc0' else photo['license_code'].upper().replace('CC-','CC ')
    dims=photo.get('original_dimensions') or {'width':width,'height':height}
    return {'subject':b['commonName'],'scientificName':b['scientificName'],
            'sourceTitle':taxon['name']+' · iNaturalist photo '+str(photo['id']),
            'provider':'iNaturalist','photoURL':photo_url,'originalURL':photo_url,'imageURL':url,
            'authorName':photo.get('attribution_name') or photo['attribution'],
            'attribution':photo['attribution'],'licenseName':license,'licenseCode':photo['license_code'],
            'licenseURL':photo_url,'sourceWidth':dims['width'],'sourceHeight':dims['height'],
            'width':width,'height':height,'description':'Taxon-selected reference photograph of '+taxon['name']+'.',
            'retrievedAt':'2026-12-09','inputSHA256':hashlib.sha256(pixels).hexdigest(),
            'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'processing':'Resized to at most 640 pixels wide; JPEG quality 90. No generative changes.',
            'representative':False,'taxonID':taxon['id']}


def main():
    CACHE.mkdir(parents=True,exist_ok=True);DEST.mkdir(parents=True,exist_ok=True)
    entries=json.loads((HERE/'data/environmental.json').read_text())['entries']
    selected=pages_for(entries)
    information=infos(list(set(selected.values())))
    credits_path=HERE/'data/environmental-photos.json'
    credits=json.loads(credits_path.read_text()) if credits_path.exists() else {}
    failures={}
    def work(b):
        if b['code'] in credits and (DEST/(b['code']+'.jpg')).exists():return b['code'],credits[b['code']]
        name=selected.get(b['code']);info=information.get(name.replace('_',' ')) if name else None
        if not info or not valid(info):
            choice=search(b)
            if not choice:return b['code'],naturalist(b)
            name,info=choice
        return b['code'],download(b,name,info)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(work,b):b for b in entries}
        for future in concurrent.futures.as_completed(futures):
            b=futures[future]
            try:
                code,record=future.result();credits[code]=record
                credits_path.write_text(json.dumps(dict(sorted(credits.items())),indent=2,ensure_ascii=False)+'\n')
                if len(credits)%10==0:print('Credited photographs:',len(credits),flush=True)
            except Exception as error:
                failures[b['code']]=str(error);print('Needs photo review:',b['commonName'],str(error),flush=True)
    (CACHE/'needs-review.json').write_text(json.dumps(failures,indent=2)+'\n')
    print('Reference photo coverage:',len(credits),'of',len(entries),flush=True)
    if failures:raise SystemExit(1)


if __name__=='__main__':main()
