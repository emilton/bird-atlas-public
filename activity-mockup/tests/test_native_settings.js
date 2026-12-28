const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM} = require('jsdom');
const read = name => fs.readFileSync(__dirname + '/../' + name, 'utf8');
const flush = async () => { for (let i=0;i<6;i++) await new Promise(setImmediate); };

test('Pi Settings reveals Standard options immediately and saves the chosen physical microphone with mode', async () => {
  const html = read('settings.html').replace('data-device="preview"', 'data-device="connected"')
    .replace('<!--microphone-settings-->', read('microphone-settings.html'))
    .replace('<!--phone-alert-settings-->', read('../station-container/microphones/push-settings.html'))
    .replace('<form id="profile">', read('../station-lab/pi-kit/wifi/wifi.html') + '<form id="profile">');
  const dom = new JSDOM(html, {url:'http://garden.local/birds/atlas/settings.html', runScripts:'outside-only'});
  const w = dom.window, d = w.document, calls = [];
  d.getElementById('catalog').textContent = '[]';
  let mode = {embedded:true,microphone:'primary'}, selected = 'automatic';
  let display = {horizontal:true};
  let profile = {window_s:3,overlap_s:1.5,threshold:.85,species_thresholds:{}};
  const result = value => ({ok:true,status:200,headers:{get:key=>key==='ETag' ? '"revision"' : null},json:async()=>value});
  w.AbortSignal = AbortSignal; w.setInterval = () => 0;
  w.fetch = async (url, options={}) => {
    const body = options.body && JSON.parse(options.body); calls.push([url,body]);
    if (url === '/api/detector?station-mode=1') return result(mode);
    if (url === '/api/detector?display=1') return result(display);
    if (url === '/api/detector' && body?.display) {display = body.display; return result(display);}
    if (url === '/api/detector' && body?.station_mode) {mode = body.station_mode; return result(mode);}
    if (url === '/api/detector') { if (body) profile = body; return result(profile); }
    if (url === '/api/detector/history') return result([]);
    if (url === '/api/capture/settings') {
      if (body) {selected = body.microphone; return result({microphone:selected});}
      return result({microphone:selected,inputs:[{id:'a'.repeat(16),name:'USB microphone',detail:'Snowball'}]});
    }
    throw Error('Unexpected request: ' + url);
  };
  try {
    w.eval(read('station-mode.js').replace('/*STATION_MODE_OPTIONS*/','{"hub":false}'));
    w.eval([...d.scripts].find(script => !script.type && !script.src).textContent);
    w.eval(read('microphone-settings.js')); w.eval(read('station-mode-settings.js')); await flush();
    const ordered = [...d.querySelectorAll('#main section.card[aria-labelledby], #profile .settings-actions, #history')];
    assert.deepEqual(ordered.map(section => section.id === 'history' ? 'Settings history' :
      section.classList.contains('settings-actions') ? 'Save changes' : d.getElementById(section.getAttribute('aria-labelledby')).textContent),
      ['Wi-Fi','Station name','Bird detection','Station mode','Audio settings','Microphones','Phone alerts','Save changes','Settings history']);
    assert.equal(d.querySelectorAll('form form').length, 0);
    assert.equal(d.getElementById('profile').contains(d.getElementById('wifi-form')), false);
    assert.equal(d.getElementById('profile').contains(d.getElementById('station-name-form')), false);
    assert.ok(d.getElementById('station-mode-settings').contains(d.getElementById('thermal-settings')));
    const horizontal = d.getElementById('horizontal-mode');
    assert.ok(d.getElementById('station-mode-settings').contains(horizontal));
    assert.equal(horizontal.closest('[hidden], [disabled]'),null);
    assert.equal(horizontal.checked,true);
    horizontal.click();
    assert.equal(display.horizontal,true);
    const extras = [...d.querySelectorAll('[data-standard-settings]')];
    assert.ok(extras.every(section => section.hidden));
    assert.equal(d.getElementById('microphone-settings').hidden,true);
    assert.equal(d.querySelector('[aria-labelledby="bird-heading"]').hidden,false);
    assert.equal(d.getElementById('push-settings').hidden,false);
    d.getElementById('embedded-mode').checked = false;
    d.getElementById('embedded-mode').dispatchEvent(new w.Event('change'));
    assert.ok(extras.every(section => !section.hidden));
    assert.equal(d.getElementById('settings-playback').disabled,false);
    d.getElementById('capture-microphone').value = 'a'.repeat(16);
    d.getElementById('embedded-mode').checked = true;
    d.getElementById('embedded-mode').dispatchEvent(new w.Event('change'));
    assert.equal(d.getElementById('capture-microphone').value, 'a'.repeat(16));
    assert.equal(d.getElementById('microphone-settings').hidden,true);
    d.getElementById('global').value = '.9';
    d.getElementById('save').click(); await flush();
    assert.equal(mode.embedded,true); assert.equal(selected,'a'.repeat(16));
    assert.deepEqual(display,{horizontal:false});
    assert.equal(profile.threshold,.9);
    assert.equal(d.getElementById('status').textContent,'Changes saved.');
    assert.equal(calls.filter(([url,body]) => url==='/api/detector' && body?.window_s).length,1);
    assert.equal(calls.filter(([url,body]) => url==='/api/detector' && body?.display).length,1);
  } finally {w.close();}
});
