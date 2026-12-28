import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
const source=await readFile(new URL('../dist/server/index.js',import.meta.url),'utf8');
const {default:worker}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const credential='bird_atlas_session=v1.fixture.session.signature';
const origin='https://public.example';
let upstreamHeaders,unavailable=false;
globalThis.fetch=async(target,options)=>{
 upstreamHeaders=options.headers;
 if(unavailable)throw Error('fixture outage');
 if(target.endsWith('/auth/login'))return new Response('{"ok":true}',{headers:{'Set-Cookie':credential+'; HttpOnly; Secure; SameSite=Strict','Content-Type':'application/json'}});
 if(target.endsWith('/auth/logout'))return new Response('{"ok":true}',{headers:{'Set-Cookie':'bird_atlas_session=; Max-Age=0'}});
 if(options.headers.get('Cookie')!==credential)return new Response(null,{status:401,headers:{'WWW-Authenticate':'Basic realm="legacy"'}});
 if(target.endsWith('/auth/check'))return new Response(null,{status:204});
 return new Response('fixture bytes',{status:options.headers.has('Range')?206:200});
};
const get=(path,headers={})=>worker.fetch(new Request(origin+path,{headers}));
for(const path of ['/api/status','/api/activity/clips/42','/api/microphones/live/'+'a'.repeat(32)]){
 const response=await get(path);assert.equal(response.status,401);
 assert.equal(response.headers.get('WWW-Authenticate'),null);assert.equal(response.headers.get('Cache-Control'),'no-store');
}
assert.equal((await get('/')).headers.get('Location'),'/login?next=%2F');
assert.equal((await get('/atlas/status.html')).headers.get('Location'),'/login?next=%2Fatlas%2Fstatus.html');
for(const path of ['/login','/login.css','/login.js','/login-art.png'])assert.equal((await get(path)).status,200);
assert.doesNotMatch(await(await get('/login')).text(), /id="username"/);
const png=await readFile(new URL('../worker/artwork/booper-woodland.png',import.meta.url));
const path='/assets/booper-woodland.png?v='+createHash('sha256').update(png).digest('hex').slice(0,16);
assert.equal((await get(path)).status,401,'Prewarmed artwork must not bypass login');
let response=await get(path,{Cookie:credential});assert.equal(response.status,200);
assert.match(response.headers.get('Cache-Control'),/^private,/);assert.equal(response.headers.get('Vary'),'Cookie');
assert.deepEqual(Buffer.from(await response.arrayBuffer()),png);
response=await get('/api/activity/clips/42',{Cookie:'owner=private; '+credential+'; other=ignored',Range:'bytes=0-11',Authorization:'Basic ignored','X-Atlas-Owner':'1'});
assert.equal(response.status,206);assert.equal(upstreamHeaders.get('Cookie'),credential);
assert.equal(upstreamHeaders.has('Authorization'),false);assert.equal(upstreamHeaders.has('X-Atlas-Owner'),false);
assert.equal(upstreamHeaders.get('Range'),'bytes=0-11');
assert.equal((await get('/',{Authorization:'Basic ignored'})).status,303);
assert.equal(upstreamHeaders.has('Authorization'),false);
const post=(path,headers={})=>worker.fetch(new Request(origin+path,{method:'POST',headers:{'Content-Type':'application/json',...headers},body:'{}'}));
assert.equal((await post('/auth/login',{Origin:'https://elsewhere.example'})).status,403);
response=await post('/auth/login',{Origin:origin});assert.equal(response.status,200);
assert.match(response.headers.get('Set-Cookie'),/HttpOnly; Secure; SameSite=Strict/);
assert.equal(upstreamHeaders.get('Origin'),origin);
assert.equal((await post('/auth/logout',{Origin:origin,Cookie:credential})).headers.get('Set-Cookie'),'bird_atlas_session=; Max-Age=0');
for(const environmentalPath of ['/atlas/index-environmental.html','/atlas/species/envdog.html','/atlas/species/emoji/envdog-32.png']){
 assert.equal((await get(environmentalPath,{Cookie:credential})).status,200,'Environmental guide routes must forward after login');
}
assert.equal((await get('/atlas/index-environmental.html')).status,303,'Environmental index must retain login protection');
assert.equal((await get('/atlas/index-unlisted.html',{Cookie:credential})).status,404,'Unknown subsets stay blocked');
unavailable=true;assert.equal((await get(path,{Cookie:credential})).status,502,'Cached artwork must fail closed during verifier failure');
console.log('Verified form routes, cookies, redirects, protected API/live data, cache protection, ranges and failure behavior.');
