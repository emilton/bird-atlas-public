const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM} = require('jsdom');
const base = __dirname + '/../../station-lab/pi-kit/wifi/';
const flush = async () => {for (let n=0;n<5;n++) await new Promise(setImmediate);};

async function phone({mode='hotspot', configured=false}={}) {
  const dom = new JSDOM(fs.readFileSync(base+'setup.html','utf8'), {url:'http://garden.local/setup',runScripts:'outside-only'});
  const w = dom.window, calls=[], timers=[];
  const state = {mode,stationName:'garden',stationUrl:'http://garden.local',networks:['Our Wi-Fi'],message:''};
  w.setTimeout = callback => {timers.push(callback); return timers.length;}; w.clearTimeout = () => {};
  w.fetch = async (path, options={}) => {
    calls.push([path,options]);
    if (path==='/api/wifi') return {ok:true,json:async()=>({...state})};
    if (path==='/api/push/config') return {ok:true,json:async()=>({configured,origin:configured?'https://station.example':'',settingsPath:'/birds/atlas/settings.html#push-settings'})};
    if (path==='/api/wifi/join') return {ok:true,json:async()=>({message:'Joining home Wi-Fi. Reconnect your phone and open http://garden.local/.'})};
    throw Error(path);
  };
  w.eval(fs.readFileSync(base+'wifi.js','utf8')); await flush();
  return {dom,w,d:w.document,calls,timers,state};
}

test('phone setup supports offline use without network details or advanced name fields', async()=>{
  const {dom,d,calls}=await phone();
  try {
    assert.equal(d.querySelector('[href="/birds/"]').textContent,'Use Bird Atlas now');
    assert.equal(d.getElementById('wifi-join').disabled,false);
    assert.equal(d.getElementById('setup-station-link').href,'http://garden.local/');
    assert.match(d.getElementById('setup-online-status').textContent,/locally now/);
    assert.equal(calls.some(([path])=>path==='/api/wifi/join'),false);
  } finally {dom.window.close();}
});

test('joining sends credentials only to this station, clears the password, and explains the handoff',async()=>{
  const {dom,w,d,calls,state,timers}=await phone();
  try {
    d.getElementById('wifi-ssid').value='Our Wi-Fi';d.getElementById('wifi-password').value='private-pass';
    d.getElementById('wifi-show-password').checked=true;d.getElementById('wifi-show-password').dispatchEvent(new w.Event('change'));
    assert.equal(d.getElementById('wifi-password').type,'text');
    d.getElementById('wifi-form').dispatchEvent(new w.Event('submit',{cancelable:true}));await flush();
    const [path,options]=calls.find(([path])=>path==='/api/wifi/join');
    assert.equal(path,'/api/wifi/join');assert.deepEqual(JSON.parse(options.body),{ssid:'Our Wi-Fi',password:'private-pass',hidden:false});
    assert.equal(d.getElementById('wifi-password').value,'');assert.equal(d.getElementById('wifi-password').type,'password');
    assert.match(d.getElementById('wifi-result').textContent,/garden.local/);
    state.message='Couldn’t join that network. Check the name and password, then try again.';
    await timers.at(-1)();await flush();
    assert.equal(d.getElementById('wifi-join').disabled,false);
    assert.match(d.getElementById('wifi-result').textContent,/Couldn’t join/);
  } finally {w.close();}
});

test('configured online setup uses this station HTTPS address and explains phone consent',async()=>{
  const {dom,d}=await phone({mode:'home',configured:true});
  try {
    assert.equal(d.getElementById('setup-online-link').hidden,false);
    assert.equal(d.getElementById('setup-online-link').href,'https://station.example/birds/atlas/settings.html#push-settings');
    assert.match(d.getElementById('setup-alert-help').textContent,/Add to Home Screen/);
    assert.match(d.getElementById('setup-alert-help').textContent,/Allow notifications/);
  } finally {dom.window.close();}
});

test('network loss during handoff retains recovery instructions and provides retry',async()=>{
  const {dom,w,d,timers}=await phone();
  try {
    w.fetch=async()=>{throw Error('disconnected');};await timers.at(-1)();await flush();
    assert.equal(d.getElementById('wifi-retry').hidden,false);
    assert.match(d.getElementById('wifi-state').textContent,/QR code/);
    assert.equal(d.getElementById('setup-station-link').href,'http://garden.local/');
  } finally {w.close();}
});
