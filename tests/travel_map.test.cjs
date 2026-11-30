const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function renderer() {
    const sources = new Map(), layers = [], handlers = {}, picks = [];
    const map = {
        on: (name, callback) => { handlers[name] = callback; },
        addControl() {},
        addSource(name, options) { sources.set(name, { data: options.data, setData(data) { this.data = data; } }); },
        getSource: name => sources.get(name),
        addLayer: layer => layers.push(layer),
        getLayer() { return null; },
        fitBounds(bounds, options) { this.fit = {bounds, options}; },
    };
    const context = {
        window: {}, qt: {webChannelTransport: {}},
        QWebChannel: function (_, callback) {
            callback({objects: {hub: {resourceReady: {connect() {}}, loaded() {}, mapStatus() {}, pick: (...args) => picks.push(args)}}});
        },
        maplibregl: {
            addProtocol() {}, Map: function () { return map; }, NavigationControl: function () {},
            LngLatBounds: function () { this.points = []; this.extend = p => this.points.push(p); },
        },
        document: {getElementById: () => ({textContent: ''})},
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../src/personal_hub/ui/desktop/map_assets/map.js'), 'utf8'), context);
    return {window: context.window, map, sources, layers, picks, load: () => handlers.load(),
        click: () => handlers.click({point: {}, lngLat: {lat: 41.88, lng: -87.63}})};
}

const route = () => ({type: 'FeatureCollection', features: [{type: 'Feature',
    properties: {day: '2026-11-24', color: 1},
    geometry: {type: 'LineString', coordinates: [[-87.63, 41.88], [-87.62, 41.89]]}}]});

test('pending route fit survives refresh before map style loads', () => {
    const view = renderer();
    view.window.setTravel(route(), true);
    view.window.startMap({latitude: 20, longitude: 0, zoom: 2});
    view.window.setTravel(route(), false);
    view.load();
    assert.equal(view.sources.get('travel').data.features.length, 1);
    assert.ok(view.map.fit);
    assert.equal(view.map.fit.options.duration, 0);
    assert.ok(view.layers.some(layer => layer.id === 'travel-lines'));
});

test('coordinates stay local, poles are clamped only in render data, clearing removes route', () => {
    const view = renderer();
    view.window.startMap({latitude: 20, longitude: 0, zoom: 2});
    view.load();
    const data = route();
    data.features[0].geometry.coordinates[0][1] = 90;
    view.window.setTravel(data, true);
    assert.equal(data.features[0].geometry.coordinates[0][1], 90);
    assert.equal(view.sources.get('travel').data.features[0].geometry.coordinates[0][1], 85.051129);
    view.window.setTravel({type: 'FeatureCollection', features: []});
    assert.equal(view.sources.get('travel').data.features.length, 0);
});

test('travel review disables place creation clicks while Places preserves them', async () => {
    const view = renderer();
    view.window.setTravel(route(), true, true);
    view.window.startMap({latitude: 20, longitude: 0, zoom: 2});
    view.load();
    await view.click();
    assert.equal(view.picks.length, 0);
    const places = renderer();
    places.window.startMap({latitude: 20, longitude: 0, zoom: 2});
    places.load();
    await places.click();
    assert.equal(places.picks.length, 1);
});
