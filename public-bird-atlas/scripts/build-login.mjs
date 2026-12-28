import {readFile,writeFile} from 'node:fs/promises';
const target = new URL('../dist/server/index.js',import.meta.url);
const source = await readFile(target,'utf8');
const marker='/* BIRD_ATLAS_LOGIN */ {}';
if(source.split(marker).length!==2) throw Error('Expected one login asset marker');
const assets={};
for(const name of ['login.html','login.css','login.js']) assets[name]=await readFile(new URL('../worker/'+name,import.meta.url),'utf8');
await writeFile(target,source.replace(marker,JSON.stringify(assets)));
