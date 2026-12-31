/* Hub-owned glue. Personal labels and notes are never inserted as HTML. */
"use strict";
let hub, map, sequence = 0, features = [], pending = new Map();
const empty = {type: "FeatureCollection", features: []};
let travel = empty, fitTravel = false, travelReview = false;
new QWebChannel(qt.webChannelTransport, channel => {
    hub = channel.objects.hub;
    hub.resourceReady.connect((id, encoded, error) => {
        const entry = pending.get(id);
        if (!entry) return;
        pending.delete(id);
        if (error) { entry.reject(new Error(error)); return; }
        try {
            const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
            const data = entry.type === "json" ? JSON.parse(new TextDecoder().decode(bytes)) : bytes.buffer;
            entry.resolve({data});
        } catch (_) { entry.reject(new Error("Invalid map resource")); }
    });
    maplibregl.addProtocol("hubmap", (params, controller) => new Promise((resolve, reject) => {
        const id = ++sequence;
        pending.set(id, {resolve, reject, type: params.type});
        controller.signal.addEventListener("abort", () => {
            pending.delete(id);
            hub.cancelResource(id);
            reject(new Error("Map request cancelled"));
        }, {once: true});
        hub.requestResource(id, params.url.replace(/^hubmap:\/\//, "https://"));
    }));
    hub.loaded();
});
window.startMap = position => {
    if (map) return;
    try {
    map = new maplibregl.Map({
        container: "map", style: "hubmap://tiles.openfreemap.org/styles/liberty",
        center: [position.longitude, position.latitude], zoom: position.zoom,
        maxZoom: 19, attributionControl: false, collectResourceTiming: false,
        renderWorldCopies: true, refreshExpiredTiles: false,
        transformRequest: url => ({url: url.replace(/^https:\/\//, "hubmap://")})
    });
    } catch (_) {
        document.getElementById("hint").textContent = "Map graphics could not initialize. Saved places remain available below.";
        hub.mapStatus(false);
        return;
    }
    map.addControl(new maplibregl.NavigationControl({showCompass: false}), "top-right");
    map.on("error", () => hub.mapStatus(false));
    map.on("load", () => {
        map.addSource("places", {type: "geojson", data: empty, cluster: true, clusterRadius: 40});
        map.addLayer({id: "clusters", type: "circle", source: "places", filter: ["has", "point_count"],
            paint: {"circle-color": "#245f91", "circle-radius": 21, "circle-stroke-width": 2, "circle-stroke-color": "#fff"}});
        map.addLayer({id: "counts", type: "symbol", source: "places", filter: ["has", "point_count"],
            layout: {"text-field": ["get", "point_count_abbreviated"], "text-size": 12,
                "text-font": ["Noto Sans Regular"]}, paint: {"text-color": "#fff"}});
        map.addLayer({id: "pins", type: "circle", source: "places", filter: ["!", ["has", "point_count"]],
            paint: {"circle-color": ["case", ["get", "visited"], "#20734c", "#bc6b21"],
                "circle-radius": ["case", ["get", "favorite"], 10, 7],
                "circle-stroke-color": "#fff", "circle-stroke-width": 2}});
        window.setPlaces(features);
        map.addSource("travel", {type: "geojson", data: empty});
        const travelColor = ["match", ["get", "color"], 0, "#58bfa5", 1, "#62a6ef",
            2, "#e6a45d", 3, "#bf87e8", 4, "#ef7991", 5, "#a4b857", "#7bc8da"];
        map.addLayer({id: "travel-lines", type: "line", source: "travel",
            filter: ["==", ["geometry-type"], "LineString"],
            paint: {"line-color": travelColor, "line-width": 4, "line-opacity": 0.9}});
        map.addLayer({id: "travel-uncertainty", type: "circle", source: "travel",
            filter: ["all", ["==", ["geometry-type"], "Point"],
                ["==", ["get", "current"], true], ["==", ["get", "approximate"], true]],
            paint: {"circle-color": "#64748b", "circle-opacity": 0.15,
                "circle-stroke-color": "#64748b", "circle-stroke-width": 1,
                "circle-radius": ["interpolate", ["exponential", 2], ["zoom"],
                    0, ["get", "uncertainty_zoom0"],
                    20, ["*", 1048576, ["get", "uncertainty_zoom0"]]]}});
        map.addLayer({id: "travel-points", type: "circle", source: "travel",
            filter: ["==", ["geometry-type"], "Point"],
            paint: {"circle-color": ["case", ["boolean", ["get", "approximate"], false], "#64748b", travelColor], "circle-radius": ["case", ["boolean", ["get", "current"], false], 9, 5],
                "circle-stroke-color": "#fff", "circle-stroke-width": 1}});
        window.setTravel(travel, fitTravel);
        hub.mapStatus(true);
    });
    map.on("click", async event => {
        if (travelReview) return;
        const hits = map.getLayer("pins") ? map.queryRenderedFeatures(event.point, {layers: ["pins", "clusters"]}) : [];
        if (hits.length && hits[0].properties.cluster) {
            const zoom = await map.getSource("places").getClusterExpansionZoom(hits[0].properties.cluster_id);
            map.easeTo({center: hits[0].geometry.coordinates, zoom});
        } else if (hits.length) {
            hub.select(hits[0].properties.id);
        } else {
            hub.pick(event.lngLat.lat, ((event.lngLat.lng + 180) % 360 + 360) % 360 - 180);
        }
    });
    map.on("moveend", () => {
        const center = map.getCenter();
        hub.moved(JSON.stringify({latitude: center.lat,
            longitude: ((center.lng + 180) % 360 + 360) % 360 - 180, zoom: map.getZoom()}));
    });
};
window.setPlaces = data => {
    features = data;
    if (map && map.getSource("places")) map.getSource("places").setData({type: "FeatureCollection", features});
};
window.goTo = position => {
    if (map) map.jumpTo({center: [position.longitude, position.latitude], zoom: position.zoom});
};
window.setTravel = (data, fit = false, review = false) => {
    travelReview = travelReview || review;
    if (travelReview) document.getElementById("hint").textContent = "Travel history · lines join recorded fixes; gaps remain unrecorded";
    travel = data; fitTravel = fitTravel || fit;
    if (!map || !map.getSource("travel")) return;
    const shouldFit = fitTravel;
    fitTravel = false;
    // Keep precise originals in native storage; Mercator cannot show the poles.
    const bounded = JSON.parse(JSON.stringify(data));
    const coordinates = [];
    for (const feature of bounded.features) {
        const points = feature.geometry.type === "Point" ? [feature.geometry.coordinates] : feature.geometry.coordinates;
        for (const point of points) {
            point[1] = Math.max(-85.051129, Math.min(85.051129, point[1]));
            coordinates.push(point);
        }
    }
    map.getSource("travel").setData(bounded);
    if (shouldFit && coordinates.length) {
        const bounds = new maplibregl.LngLatBounds();
        for (const point of coordinates) bounds.extend(point);
        map.fitBounds(bounds, {padding: 32, maxZoom: 16, duration: 0});
    }
};
