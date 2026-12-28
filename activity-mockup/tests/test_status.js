const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require('jsdom');
const html=fs.readFileSync(__dirname+'/../status.html','utf8').replace('data-device="preview"','data-device="connected"');
const flush=async()=>{for(let n=0;n<4;n++)await new Promise(setImmediate);};
for(const [state,audio] of [['Paused for browsing','Paused for browsing'],['Live listening','0 monitoring · 1 live']]) {
 test('Status identifies the Air and reports '+state+' through the existing online metadata route',async()=>{
  const d=new JSDOM(html,{url:'https://station.example/atlas/status.html',runScripts:'outside-only',pretendToBeVisual:true});
  const w=d.window,requests=[];
  w.birdAtlasMode={hub:true,read:()=>({embedded:true})};
  w.setTimeout=()=>0;w.clearTimeout=()=>{};
  w.fetch=async (url,options={})=>{
   requests.push(url);
   if(url==='/api/display/current.png')return {ok:true,status:204,headers:new Headers()};
   if(url==='/api/status'){
    if(options.credentials==='omit')return {ok:false,status:401};
    return {ok:true,json:async()=>({model:'Bird Atlas station',detector:'Unavailable',runs:[],saved:{window_s:3},services:{'Last stored detection':'2026-12-05 00:15'}})};
   }
   assert.equal(url,'/api/microphones/stations?status=1');
   return {ok:true,json:async()=>({model:'Apple MacBook Air (MacBookAir9,1)',detector:state,audio,microphones:[{id:'usb',name:'Snowball',state:state==='Live listening'?'Live feed':state}]})};
  };
  w.eval(d.window.document.querySelector('script').textContent);await flush();
  assert.match(w.document.getElementById('model').textContent,/Apple MacBook Air/);
  assert.equal(w.document.getElementById('detector').textContent,state);
  assert.match(w.document.getElementById('runs').textContent,/Snowball/);
  assert.match(w.document.getElementById('services').textContent,new RegExp(audio.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')));
  assert(!requests.some(url=>url.includes('/hardware')));
  w.close();
 });
}

test('Current screen follows the live image and keeps the correct shape while asleep',async t=>{
 const d=new JSDOM(html,{url:'http://station.local/status.html',runScripts:'outside-only',pretendToBeVisual:true});
 t.after(()=>d.window.close());
 const w=d.window,screen=w.document.getElementById('screen-image');
 const state=w.document.getElementById('screen-state'),layout=screen.closest('.status-layout');
 let poll,frame=new Response(null,{status:204,headers:{'X-Display-Orientation':'horizontal'}});
 w.setTimeout=(fn,ms)=>{if(ms===1000)poll=fn;};
 w.clearTimeout=()=>{};
 w.fetch=async url=>url==='/api/display/current.png'?frame:new Response(null,{status:503});
 w.URL.createObjectURL=()=> 'blob:screen';
 w.URL.revokeObjectURL=()=>{};
 let width=32;
 screen.decode=async()=>{
  Object.defineProperty(screen,'naturalWidth',{value:width,configurable:true});
  Object.defineProperty(screen,'naturalHeight',{value:width===32?128:32,configurable:true});
 };
 function check(horizontal,label){
  assert.equal(layout.classList.contains('horizontal'),horizontal);
  assert.equal(screen.hidden,label!=='Live display');
  assert.equal(state.textContent,label);
 }
 w.eval(w.document.querySelector('script').textContent);
 await flush();
 check(true,'Display asleep');
 frame=new Response('portrait');
 await poll();
 check(false,'Live display');
 width=128;
 frame=new Response('horizontal');
 await poll();
 check(true,'Live display');
 frame=new Response(null,{status:204});
 await poll();
 check(true,'Display asleep');
 frame=new Response(null,{status:204,headers:{'X-Display-Orientation':'portrait'}});
 await poll();
 check(false,'Display asleep');
 frame=new Response(null,{status:503});
 await poll();
 check(false,'Display unavailable');
});
