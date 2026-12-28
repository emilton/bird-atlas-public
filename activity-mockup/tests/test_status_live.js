const assert = require("node:assert/strict");
const fs = require("node:fs");
const {test} = require("node:test");
const {JSDOM} = require("jsdom");
const source = fs.readFileSync(__dirname + "/../status-live.js", "utf8");
const html = fs.readFileSync(__dirname + "/../status.html", "utf8");
const flush = async () => { for (let i=0;i<4;i++) await new Promise(setImmediate); };

async function page({auth=false, conflict=false, embedded=false, late=false}={}) {
  const dom = new JSDOM(html, {url:"https://station.example/birds/atlas/status.html?mic=aaaaaaaaaaaaaaaa", runScripts:"outside-only", pretendToBeVisual:true});
  const win=dom.window, doc=win.document, requests=[], contexts=[], buffers=[];
  let hidden=false, controller, releaseGrant;
  Object.defineProperty(doc,"hidden",{get:()=>hidden});
  win.TextEncoder=TextEncoder;
  win.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  win.HTMLDialogElement.prototype.close=function(value){this.returnValue=value;this.open=false;this.dispatchEvent(new win.Event("close"));};
  win.birdAtlasMode={hub:true,ready:Promise.resolve(),read:()=>({embedded,microphone:"aaaaaaaaaaaaaaaa"})};
  class Audio {
    constructor(){this.currentTime=0;this.destination={};contexts.push(this);}
    createGain(){return {gain:{value:1,setTargetAtTime(){}},connect(){}};}
    resume(){this.resumed=true;return Promise.resolve();}
    close(){this.closed=true;return Promise.resolve();}
    createBuffer(channels,frames,rate){const data=new Float32Array(frames);buffers.push(data);return {duration:frames/rate,getChannelData:()=>data};}
    createBufferSource(){return {connect(){},disconnect(){},start(){queueMicrotask(()=>this.onended?.());}};}
  }
  win.AudioContext=Audio;
  win.fetch=async (url,options={})=>{
    requests.push({url,...options});
    if(url==="/api/microphones/settings")return new Response(JSON.stringify([
      {id:"primary",name:"Camera",saved:{},connected:true,restricted:embedded},
      {id:"aaaaaaaaaaaaaaaa",name:"USB",saved:{},connected:true,restricted:false},
      {id:"bbbbbbbbbbbbbbbb",name:"Unplugged",saved:{},connected:false,restricted:false}]));
    if(url==="/api/microphones/stop")return new Response('{}');
    if(url==="/api/microphones/listen"){
      if(auth&&!options.headers["X-Bird-Atlas-Password"])return new Response('{}',{status:401});
      if(conflict&&!JSON.parse(options.body).replace)return new Response('{"error":"Already listening"}',{status:409});
      if(late)await new Promise(resolve=>{releaseGrant=resolve;});
      return new Response(JSON.stringify({url:"/api/microphones/live/"+"t".repeat(32)}));
    }
    if(url.startsWith("/api/microphones/live/")){
      const body=new ReadableStream({start(c){controller=c;}});
      options.signal.addEventListener("abort",()=>controller.error(new Error("aborted")),{once:true});
      return new Response(body,{headers:{"Content-Type":"audio/L16; rate=24000; channels=1"}});
    }
    throw Error("Unexpected URL "+url);
  };
  win.eval(source);await flush();
  return {win,doc,requests,contexts,buffers,button:doc.getElementById("live-feed"),
    emit:bytes=>controller.enqueue(bytes),finish:()=>controller.close(),resolve:()=>releaseGrant(),
    hide:async()=>{hidden=true;doc.dispatchEvent(new win.Event("visibilitychange"));await flush();},
    close:async()=>{win.dispatchEvent(new win.Event("pagehide"));await flush();win.close();}};
}

test("Status never autoplays; selected microphone streams split PCM packets and Stop releases it",async()=>{
  const p=await page();
  try {
    assert.equal(p.requests.length,1);assert.equal(p.contexts.length,0);
    assert.equal(p.doc.getElementById("live-microphone").value,"aaaaaaaaaaaaaaaa");
    p.button.click();await flush();
    assert.equal(p.contexts[0].resumed,true);
    assert.equal(JSON.parse(p.requests.find(r=>r.url.endsWith("/listen")).body).id,"aaaaaaaaaaaaaaaa");
    const bytes=new Uint8Array(4800);bytes.set([0x7f,0xff,0x80,0]);
    p.emit(bytes.slice(0,3));p.emit(bytes.slice(3));await flush();
    assert.equal(p.buffers[0][0],32767/32768);assert.equal(p.buffers[0][1],-1);
    assert.match(p.doc.getElementById("live-message").textContent,/Listening to USB/);
    p.button.click();await flush();
    assert.equal(p.contexts[0].closed,true);assert.equal(p.button.getAttribute("aria-pressed"),"false");
    assert.equal(p.requests.filter(r=>r.url.endsWith("/stop")).length,1);
  } finally {await p.close();}
});

test("public live controls prompt on click and use the same password for grant and release",async()=>{
  const p=await page({auth:true});
  try {
    p.button.click();await flush();assert.equal(p.doc.querySelector("dialog").open,true);
    p.doc.getElementById("live-password").value="test-only-password";
    p.doc.querySelector("dialog").close("continue");await flush();
    const grants=p.requests.filter(r=>r.url.endsWith("/listen"));assert.equal(grants.length,2);
    const encoded=Buffer.from("test-only-password").toString("base64");
    assert.equal(grants[1].headers["X-Bird-Atlas-Password"],encoded);
    assert.equal(p.doc.getElementById("live-password").value,"");
    await p.hide();
    assert.equal(p.requests.find(r=>r.url.endsWith("/stop")).headers["X-Bird-Atlas-Password"],encoded);
    assert.equal(p.contexts[0].closed,true);
  } finally {await p.close();}
});

test("embedded mode exposes just its selected input and grants explicit listening during browsing",async()=>{
  const p=await page({embedded:true});
  try {
    assert.equal(p.doc.getElementById("live-microphone").options.length,1);
    assert.equal(p.button.disabled,false);p.button.click();await flush();
    assert.equal(p.button.getAttribute("aria-pressed"),"true");
    await p.hide();assert.equal(p.contexts[0].closed,true);
  } finally {await p.close();}
});

test("a conflict requires explicit Restart and a canceled late grant is released without playing",async()=>{
  const p=await page({conflict:true});
  try {
    p.button.click();await flush();assert.match(p.button.textContent,/Restart/);
    p.button.click();await flush();assert.equal(JSON.parse(p.requests.filter(r=>r.url.endsWith("/listen")).at(-1).body).replace,true);
  } finally {await p.close();}
  const late=await page({late:true});
  try {
    late.button.click();await flush();late.button.click();late.resolve();await flush();
    assert.equal(late.requests.some(r=>r.url.includes("/live/")),false);
    assert.equal(late.requests.filter(r=>r.url.endsWith("/stop")).length,1);
  } finally {await late.close();}
});
