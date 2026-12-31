const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../src/personal_hub/browser_time/extension/background.js'), 'utf8');
const event = () => ({handlers: [], addListener(f) {this.handlers.push(f);}});
function element() {
  return {children: [], style: {}, textContent: '', addEventListener() {},
    replaceChildren() {this.children = [];}, append(child) {this.children.push(child);},
    setAttribute(name, value) {this[name] = value;}};
}
function popupDocument(elements = {}) {
  return {getElementById: id => elements[id] ||= element(), createElement: element};
}
async function harness(enabled = true, options = {}) {
  const messages = [], intervals = [], state = {enabled, browser: options.browser};
  let reads = 0;
  const native = {postMessage: m => messages.push(m), onMessage: event(), onDisconnect: event(), disconnect() {}};
  const badge = {};
  const drawings = [];
  class OffscreenCanvas {
    constructor(width, height) {this.width = width; this.height = height;}
    getContext() {
      const canvas = this;
      return new Proxy({
        drawImage(bitmap) {canvas.defaultIcon = bitmap.defaultIcon;},
        getImageData() {return {width: canvas.width, height: canvas.height,
          data: new Uint8ClampedArray(canvas.width * canvas.height * 4).fill(options.emptyIcon ? 0 : canvas.defaultIcon ? 80 : 255)};},
      }, {get(target, key) {return target[key] || (() => {});},
        set(target, key, value) {drawings.push({key, value}); target[key] = value; return true;}});
    }
  }
  const chrome = {
    action: {setIcon: v => Object.assign(badge, v), setBadgeText: v => Object.assign(badge, v), setBadgeBackgroundColor: v => Object.assign(badge, v), setTitle: v => Object.assign(badge, v)},
    storage: {local: {get: async () => state, set: async value => Object.assign(state, value)}, onChanged: event()},
    permissions: {contains: async () => true, onRemoved: event()},
    runtime: {getURL: path => `chrome-extension://${'a'.repeat(32)}/${path.replace(/^\//, '')}`, connectNative: () => native, onStartup: event(), onInstalled: event(), onMessage: event(), onConnect: event()},
    alarms: {create() {}, onAlarm: event()},
    windows: {getLastFocused: async () => ({id: 1, focused: true, incognito: false, type: 'normal'}), onFocusChanged: event()},
    tabs: {query: async () => {reads++; return [{url: 'https://example.com/private?q=secret'}];}, onActivated: event(), onUpdated: event(), onRemoved: event()},
  };
  const fetches = [];
  const context = vm.createContext({chrome, OffscreenCanvas, AbortController, Blob, setTimeout, clearTimeout,
    btoa: value => Buffer.from(value, 'binary').toString('base64'),
    createImageBitmap: async blob => ({width: 32, height: 32,
      defaultIcon: new Uint8Array(await blob.arrayBuffer())[0] === 1, close() {}}),
    fetch: async (url, init) => {
      fetches.push(url);
      if (options.fetch) return options.fetch(url, init);
      const chunks = [new Uint8Array(options.oversizeIcon ? 32769 : 10).fill(options.genericIcon || url.includes('favicon.invalid') ? 1 : 2)];
      return {ok: true, body: {getReader: () => ({read: async () => chunks.length ? {value: chunks.pop(), done: false} : {done: true}, cancel: async () => {}, releaseLock() {}})}};
    }, navigator: options.navigator || {userAgent: 'Chrome'}, URL, setInterval(f) {intervals.push(f); return 1;}, clearInterval() {}});
  vm.runInContext(source, context);
  const flush = () => new Promise(resolve => setImmediate(resolve));
  await flush();
  return {chrome, native, context, messages, intervals, state, badge, drawings, fetches, reads: () => reads, flush};
}

const iconRequest = domain => ({domain, lease: 'b'.repeat(32)});
async function askForIcon(h, domain = 'example.com') {
  h.native.onMessage.handlers[0]({recording: true});
  await h.intervals[0]();
  h.native.onMessage.handlers[0]({recording: true, favicon_request: iconRequest(domain)});
  await h.intervals[0]();
  await h.flush();
}

test('favicons use only the local cache after a matching Hub request, without delaying samples', async () => {
  const h = await harness();
  assert.equal(h.fetches.length, 0);
  await askForIcon(h);
  assert.equal(h.messages.at(-1).favicon, undefined);
  await h.intervals[0]();
  assert.equal(Buffer.from(h.messages.at(-1).favicon, 'base64').length, 4096);
  assert.equal(h.messages.at(-1).favicon_lease, 'b'.repeat(32));
  const url = new URL(h.fetches[0]);
  assert.equal(url.protocol, 'chrome-extension:');
  assert.equal(url.pathname, '/_favicon/');
  assert.equal(url.searchParams.get('pageUrl'), 'https://example.com/private?q=secret');
  assert.equal(url.searchParams.get('allowGoogleServerFallback'), '0');
  assert.equal(url.searchParams.get('fallbackToHost'), '1');
  assert.equal(new URL(h.fetches[1]).searchParams.get('pageUrl'), 'https://favicon.invalid/');
  assert.equal(h.fetches.length, 2);
  assert.equal(JSON.stringify(h.state).includes('example.com'), false);
  assert.equal(JSON.stringify(h.messages).includes('secret'), false);
  h.native.onMessage.handlers[0]({recording: true}); // Cached or masked: no icon request.
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).favicon, undefined);
});

test('favicon lookups retain the visited HTTP page and clear on same-host navigation', async () => {
  const h = await harness();
  h.chrome.tabs.query = async () => [{url: 'http://example.com/article?local=only'}];
  await askForIcon(h);
  assert.equal(new URL(h.fetches[0]).searchParams.get('pageUrl'), 'http://example.com/article?local=only');
  await h.intervals[0]();
  assert.ok(h.messages.at(-1).favicon);
  h.chrome.tabs.query = async () => [{url: 'http://example.com/another'}];
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).favicon, undefined);
  assert.equal(JSON.stringify(h.messages).includes('article'), false);
  assert.equal(JSON.stringify(h.state).includes('local=only'), false);
});

test('excluded/mismatched sites, empty icons, oversize responses and unavailable API keep initials', async () => {
  const mismatch = await harness();
  await askForIcon(mismatch, 'blocked.org');
  assert.equal(mismatch.fetches.length, 0);
  for (const options of [{genericIcon: true}, {emptyIcon: true}, {oversizeIcon: true}, {fetch: async () => {throw new Error('unavailable');}}]) {
    const h = await harness(true, options);
    await askForIcon(h);
    await h.intervals[0]();
    assert.equal(h.messages.at(-1).favicon, undefined);
    assert.equal(h.fetches.length, options.genericIcon ? 2 : 1); // Failures are throttled.
  }
});

test('private tabs, stale requests, pause and in-flight tab changes cannot send favicon pixels', async () => {
  const h = await harness();
  await askForIcon(h);
  h.chrome.tabs.query = async () => [{url: 'https://example.com', incognito: true}];
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).favicon, undefined);
  assert.equal(h.messages.at(-1).domain, null);
  h.native.onMessage.handlers[0]({recording: true, favicon_request: iconRequest('example.com')});
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).favicon, undefined);

  let resolve;
  const inflight = await harness(true, {fetch: () => new Promise(r => {resolve = r;})});
  await askForIcon(inflight);
  inflight.chrome.tabs.query = async () => [{url: 'https://other.org'}];
  await inflight.intervals[0]();
  resolve({ok: false});
  await inflight.flush();
  await inflight.intervals[0]();
  assert.equal(inflight.messages.at(-1).favicon, undefined);
  assert.equal(inflight.messages.at(-1).domain, 'other.org');
  inflight.native.onMessage.handlers[0]({recording: false});
  await inflight.intervals[0]();
  assert.equal(inflight.messages.at(-1).favicon, undefined);
});
test('no URL access until both extension and Hub opt in', async () => {
  const disabled = await harness(false);
  assert.equal(disabled.messages.length, 0);
  assert.equal(disabled.reads(), 0);
  const h = await harness();
  assert.equal(h.messages[0].domain, null);
  assert.equal(h.reads(), 0);
  h.native.onMessage.handlers[0]({recording: true});
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).domain, 'example.com');
  assert.equal(JSON.stringify(h.messages).includes('secret'), false);
  assert.equal(JSON.stringify(h.state).includes('example.com'), false);
  h.chrome.windows.getLastFocused = async () => ({id: 1, focused: false});
  await h.intervals[0]();
  assert.equal(h.messages.at(-1).domain, null);
});
test('private windows and non-web/local addresses excluded', async () => {
  const h = await harness();
  h.native.onMessage.handlers[0]({recording: true});
  h.chrome.windows.getLastFocused = async () => ({id: 1, focused: true, incognito: true, type: 'normal'});
  await h.intervals[0]();
  assert.equal(h.reads(), 0);
  for (const raw of ['chrome://settings', 'file:///secret', 'https://127.0.0.1', 'https://printer.local', 'https://localhost', 'https://[::1]']) {
    assert.equal(vm.runInContext(`domainOf(${JSON.stringify(raw)})`, h.context), null);
  }
  assert.equal(vm.runInContext('domainOf("https://mail.example.co.uk/private")', h.context), 'mail.example.co.uk');
});
test('permission revocation stops collection', async () => {
  const h = await harness();
  h.native.onMessage.handlers[0]({recording: true});
  h.chrome.permissions.contains = async () => false;
  await h.chrome.permissions.onRemoved.handlers[0]();
  const count = h.messages.length;
  await h.intervals[0]();
  assert.equal(h.messages.length, count);
  assert.equal(h.state.enabled, false);
});
test('popup requests permission directly from the click gesture', async () => {
  let click, requested = false;
  const elements = {browser: {addEventListener() {}}, toggle: {addEventListener: (_name, f) => {click = f;}}, status: {}};
  const chrome = {
    runtime: {connect: () => ({})},
    storage: {local: {get: async () => ({enabled: false}), set: async () => {}}, onChanged: event()},
    permissions: {request: () => {requested = true; return Promise.resolve(true);}},
  };
  const popup = fs.readFileSync(path.join(__dirname, '../src/personal_hub/browser_time/extension/popup.js'), 'utf8');
  vm.runInNewContext(popup, {chrome, document: popupDocument(elements), setInterval() {}});
  await new Promise(resolve => setImmediate(resolve));
  const done = click();
  assert.equal(requested, true);
  await done;
});


test('Brave detection works with a Chrome user agent and has an explicit fallback', async () => {
  const brave = await harness(true, {navigator: {userAgent: 'Chrome', brave: {isBrave: async () => true}}});
  assert.equal(brave.messages[0].browser, 'brave');
  const choice = await harness(true, {browser: 'brave'});
  assert.equal(choice.messages[0].browser, 'brave');
  const unavailable = await harness(true, {browser: 'brave', navigator: {userAgent: 'Chrome', brave: {isBrave: async () => {throw new Error('blocked');}}}});
  assert.equal(unavailable.messages[0].browser, 'brave');
  const rejected = await harness(true, {navigator: {userAgent: 'Chrome', brave: {isBrave: async () => {throw new Error('unavailable');}}}});
  assert.equal(rejected.messages[0].browser, 'chrome');
  const edge = await harness(true, {navigator: {userAgent: 'Chrome Edg/123'}});
  assert.equal(edge.messages[0].browser, 'edge');
  const denied = await harness(false, {navigator: {userAgent: 'Chrome', brave: {isBrave: async () => {throw new Error('must not probe before consent');}}}});
  assert.equal(denied.messages.length, 0);
});

test('changing the browser choice reconnects with the new identity', async () => {
  const h = await harness();
  h.state.browser = 'brave';
  h.chrome.storage.onChanged.handlers[0]({browser: {newValue: 'brave'}}, 'local');
  await h.flush();
  assert.equal(h.messages.at(-1).browser, 'brave');
  assert.equal(h.messages.at(-1).domain, null);
});
test('popup saves the explicit Brave choice when automatic detection is unavailable', async () => {
  let change;
  const state = {enabled: false};
  const elements = {browser: {value: '', addEventListener: (_name, f) => {change = f;}}, toggle: {addEventListener() {}}, status: {}};
  const chrome = {runtime: {connect: () => ({})}, storage: {local: {get: async () => state, set: async value => Object.assign(state, value)}, onChanged: event()}, permissions: {request: async () => true}};
  const popup = fs.readFileSync(path.join(__dirname, '../src/personal_hub/browser_time/extension/popup.js'), 'utf8');
  vm.runInNewContext(popup, {chrome, document: popupDocument(elements), setInterval() {}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements.browser.value, '');
  await change({target: {value: 'brave'}});
  assert.equal(state.browser, 'brave');
});
test('late disconnect from the previous browser choice does not close its replacement', async () => {
  const h = await harness();
  const next = {postMessage: message => h.messages.push(message), onMessage: event(), onDisconnect: event(), disconnect() {}};
  h.chrome.runtime.connectNative = () => next;
  h.state.browser = 'brave';
  h.chrome.storage.onChanged.handlers[0]({browser: {newValue: 'brave'}}, 'local');
  await h.flush();
  h.native.onDisconnect.handlers[0]();
  next.onMessage.handlers[0]({recording: true});
  await h.intervals.at(-1)();
  assert.equal(h.messages.at(-1).browser, 'brave');
  assert.equal(h.messages.at(-1).domain, 'example.com');
});


test('native connection errors have useful fixed descriptions without leaking paths', async () => {
  const h = await harness();
  h.chrome.runtime.lastError = {message: 'Specified native messaging host not found.'};
  h.native.onDisconnect.handlers[0]();
  assert.match(h.state.status, /not registered/);
  for (const [message, expected] of [
    ['Access to the specified native messaging host is forbidden.', /not authorized/],
    ['Native host has exited. C:/private/name.exe', /could not stay running/],
    ['Unknown error involving C:/private/name.exe', /connection failed/],
  ]) {
    const text = vm.runInContext(`connectionStatus(${JSON.stringify(message)})`, h.context);
    assert.match(text, expected);
    assert.equal(text.includes('private'), false);
  }
});

test('badge requires a saved interval acknowledgement and clears on tab change, pause and disconnect', async () => {
  const h = await harness();
  assert.equal(h.badge.text, 'WAIT');
  h.native.onMessage.handlers[0]({recording: true, state: 'waiting'});
  await h.intervals[0]();
  h.native.onMessage.handlers[0]({recording: true, state: 'recording'});
  assert.equal(h.badge.text, 'REC');
  assert.equal(h.badge.imageData[16].width, 16);
  assert.equal(h.badge.imageData[32].width, 32);
  assert.ok(h.drawings.some(d => d.key === 'fillStyle' && d.value === '#53bda4'));
  assert.equal(h.badge.title.includes('example.com'), false);
  h.chrome.tabs.query = async () => [{url: 'https://other.org'}];
  await h.intervals[0]();
  assert.equal(h.badge.text, 'WAIT');
  h.native.onMessage.handlers[0]({recording: true, state: 'waiting'});
  h.native.onDisconnect.handlers[0]();
  assert.equal(h.badge.text, '!');
  h.state.enabled = false;
  h.chrome.storage.onChanged.handlers[0]({enabled: {newValue: false}}, 'local');
  await h.flush();
  assert.equal(h.badge.text, 'OFF');
});
test('badge distinguishes idle, focus and excluded pages; older helper cannot claim recording', async () => {
  const h = await harness();
  for (const state of ['idle', 'focus', 'ineligible']) {
    h.native.onMessage.handlers[0]({recording: state === 'ineligible', state});
    assert.equal(h.badge.text, 'WAIT');
  }
  h.native.onMessage.handlers[0]({recording: true});
  assert.notEqual(h.badge.text, 'REC');
});
test('a silent helper clears recording within the response deadline', async () => {
  const h = await harness();
  vm.runInContext('lastResponse = Date.now() - 13000', h.context);
  await h.intervals[0]();
  assert.equal(h.badge.text, '!');
  assert.equal(h.badge.title.includes('stopped responding'), true);
});


test('newly granted native permission refreshes the worker once without losing consent', async () => {
  const h = await harness();
  vm.runInContext('stop()', h.context);
  let reloads = 0;
  h.chrome.runtime.connectNative = undefined;
  h.chrome.runtime.reload = () => {reloads++;};
  await vm.runInContext('connect()', h.context);
  assert.equal(reloads, 1);
  assert.equal(h.state.enabled, true);
  assert.equal(h.state.nativeApiReloadPending, true);
  assert.match(h.state.status, /Refreshing extension/);
  await vm.runInContext('connect()', h.context);
  assert.equal(reloads, 1);
  assert.match(h.state.status, /Browser connection API unavailable/);
  h.chrome.runtime.connectNative = () => h.native;
  await vm.runInContext('connect()', h.context);
  assert.equal(h.state.nativeApiReloadPending, false);
  assert.equal(h.messages.at(-1).domain, null);
});
test('missing permission does not trigger a worker reload', async () => {
  const h = await harness();
  vm.runInContext('stop()', h.context);
  let reloads = 0;
  h.chrome.runtime.connectNative = undefined;
  h.chrome.runtime.reload = () => {reloads++;};
  h.chrome.permissions.contains = async () => false;
  await vm.runInContext('connect()', h.context);
  assert.equal(reloads, 0);
  assert.equal(h.state.enabled, false);
  assert.equal(h.reads(), 0);
});

const dailyUsage = () => ({date: '2026-11-15', timezone: 'America/Chicago',
  total_seconds: 600, sites: [{domain: 'example.com', seconds: 390}, {domain: 'other.org', seconds: 150}],
  other_seconds: 60, current: {domain: 'example.com', seconds: 390}});
function getUsage(h) {
  let response;
  h.chrome.runtime.onMessage.handlers[0]({type: 'getUsage'}, {}, value => {response = value;});
  return response.usage;
}
test('toolbar shows saved focused-site time without persisting usage and clears on stale response', async () => {
  const h = await harness();
  h.native.onMessage.handlers[0]({recording: true, state: 'waiting'});
  await h.intervals[0]();
  h.native.onMessage.handlers[0]({recording: true, state: 'recording', usage: dailyUsage()});
  assert.equal(h.badge.text, '6m');
  assert.equal(getUsage(h).total_seconds, 600);
  assert.equal(JSON.stringify(h.state).includes('example.com'), false);
  assert.equal(h.badge.title.includes('example.com'), false);
  // Only display saved totals: repeated popup reads do not extrapolate time.
  assert.equal(getUsage(h).current.seconds, 390);
  vm.runInContext('lastResponse = Date.now() - 13000', h.context);
  assert.equal(getUsage(h), null);
  await h.intervals[0]();
  assert.equal(h.badge.text, '!');
});

test('tab changes and masking discard usage; delayed acknowledgements cannot restore the old site', async () => {
  const h = await harness();
  h.native.onMessage.handlers[0]({recording: true, state: 'waiting'});
  await h.intervals[0]();
  h.native.onMessage.handlers[0]({recording: true, state: 'recording', usage: dailyUsage()});
  await h.intervals[0](); // A pending old-site response.
  h.chrome.tabs.query = async () => [{url: 'https://other.org'}];
  await h.chrome.tabs.onActivated.handlers[0]();
  assert.equal(getUsage(h), null);
  assert.equal(h.badge.text, 'WAIT');
  h.native.onMessage.handlers[0]({recording: true, state: 'recording', usage: dailyUsage()});
  assert.equal(getUsage(h), null);
  h.native.onMessage.handlers[0]({recording: true, state: 'recording', usage: dailyUsage()});
  assert.equal(getUsage(h).current, null);
  assert.equal(h.badge.text, 'REC');
  await h.intervals[0]();
  h.native.onMessage.handlers[0]({recording: true, state: 'recording'}); // Masked/older helper.
  assert.equal(getUsage(h), null);
  h.native.onDisconnect.handlers[0]();
  assert.equal(getUsage(h), null);
});

test('malformed, unbounded and inconsistent native summaries are rejected', async () => {
  const h = await harness();
  for (const change of [
    {total_seconds: -1}, {other_seconds: Infinity}, {sites: Array(9).fill(dailyUsage().sites[0])},
    {sites: [{domain: '<script>evil</script>', seconds: 540}]},
    {current: {domain: 'example.com', seconds: 601}}, {total_seconds: 601},
    {sites: [{domain: 'example.com', seconds: 390}, {domain: 'example.com', seconds: 150}]},
  ]) {
    const value = {...dailyUsage(), ...change};
    h.context.testUsage = value;
    assert.equal(vm.runInContext('validUsage(testUsage)', h.context), null);
  }
  for (const [seconds, expected] of [[0, '0s'], [59, '59s'], [60, '1m'], [3599, '59m'], [3600, '1.0h'], [35999, '9.9h'], [36000, '10h']]) {
    assert.equal(vm.runInContext(`timeBadge(${seconds})`, h.context), expected);
  }
});

test('popup renders proportional bar, accessible legend, focused time and empty/paused states', async () => {
  const elements = {}, intervals = [], state = {enabled: true};
  let usage = dailyUsage();
  const chrome = {
    storage: {local: {get: async () => state}, onChanged: event()},
    runtime: {connect: () => ({}), sendMessage: async () => ({usage})},
  };
  const popup = fs.readFileSync(path.join(__dirname, '../src/personal_hub/browser_time/extension/popup.js'), 'utf8');
  vm.runInNewContext(popup, {chrome, document: popupDocument(elements), setInterval(f) {intervals.push(f);}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements['current-site'].textContent, 'example.com');
  assert.equal(elements['current-time'].textContent, '6m 30s');
  assert.equal(elements.total.textContent, '10m 0s');
  assert.deepEqual(elements.distribution.children.map(s => s.style.width), ['65%', '25%', '10%']);
  assert.equal(elements.sites.children[2].children[1].textContent, 'Other');
  assert.match(elements.distribution['aria-label'], /example.com: 65.0%/);
  assert.equal(elements.empty.hidden, true);
  usage = {...dailyUsage(), sites: [], total_seconds: 0, other_seconds: 0, current: {domain: 'example.com', seconds: 0}};
  await intervals[0]();
  assert.equal(elements['current-time'].textContent, '0s');
  assert.equal(elements.distribution.children.length, 0);
  assert.equal(elements.empty.hidden, false);
  state.enabled = false;
  await intervals[0]();
  assert.equal(elements['current-time'].textContent, '—');
  assert.equal(elements.sites.children.length, 0);
  assert.equal(elements.total.textContent, '—');
});
