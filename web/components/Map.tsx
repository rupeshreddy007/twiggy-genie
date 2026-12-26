"use client";

import "leaflet/dist/leaflet.css";
import type { Map as LeafletMap, Marker } from "leaflet";
import { useEffect, useRef } from "react";

type Point = { lat: number; lng: number };
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CREDIT = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const ICONS = {
  home: "M-7 1l7-6 7 6M-4 0v6h8V0",
  food: "M-5-6v4a2.5 2.5 0 005 0v-4M-2.5-6V7M5 7V-6c-2.5 1.5-2.5 5-2.5 7H5",
  rider: "M-5 4a2.2 2.2 0 100 .100M5 4a2.2 2.2 0 100 .100M-3 4h4.500l2-6.500h-2.500M-6.5-1h4l2 5",
};

function pin(L: typeof import("leaflet"), kind: keyof typeof ICONS) {
  return L.divIcon({
    className: "",
    iconSize: [36, 36],
    iconAnchor: [18, 18],
    html: `<span class="mappin ${kind}"><svg viewBox="-12 -12 24 24" width="22" height="22" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${ICONS[kind]}"/></svg></span>`,
  });
}

/** A map with one pin the person can drag to where they want their food. */
export function PinMap({ at, onMove }: { at: Point; onMove: (p: Point) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<LeafletMap | null>(null);
  const marker = useRef<Marker | null>(null);
  const moved = useRef(onMove);
  useEffect(() => { moved.current = onMove; });

  useEffect(() => {
    let gone = false;
    import("leaflet").then((L) => {
      if (gone || !box.current || map.current) return;
      const m = L.map(box.current, { zoomControl: true, attributionControl: true }).setView([at.lat, at.lng], 16);
      L.tileLayer(TILES, { attribution: CREDIT, maxZoom: 19 }).addTo(m);
      const mk = L.marker([at.lat, at.lng], { icon: pin(L, "home"), draggable: true, keyboard: true, title: "Delivery location. Drag to adjust." }).addTo(m);
      mk.on("dragend", () => { const p = mk.getLatLng(); moved.current({ lat: p.lat, lng: p.lng }); });
      m.on("click", (e) => { mk.setLatLng(e.latlng); moved.current({ lat: e.latlng.lat, lng: e.latlng.lng }); });
      map.current = m;
      marker.current = mk;
    });
    return () => { gone = true; map.current?.remove(); map.current = null; marker.current = null; };
    // The map is made once; later moves are applied below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    marker.current?.setLatLng([at.lat, at.lng]);
    map.current?.panTo([at.lat, at.lng]);
  }, [at.lat, at.lng]);

  return <div ref={box} className="map" role="application" aria-label="Map. Drag the pin or tap the map to set where to deliver." />;
}

/** The restaurant, the person's address and the rider moving between them. */
export function LiveMap({ from, to, outAt, arrivesAt, moving }: { from: Point; to: Point; outAt: string; arrivesAt: string; moving: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const rider = useRef<Marker | null>(null);
  const state = useRef({ moving, outAt, arrivesAt });
  useEffect(() => { state.current = { moving, outAt, arrivesAt }; });

  useEffect(() => {
    let gone = false;
    let m: LeafletMap | null = null;
    let timer: ReturnType<typeof setInterval> | undefined;
    import("leaflet").then((L) => {
      if (gone || !box.current) return;
      m = L.map(box.current, { zoomControl: false, scrollWheelZoom: false, dragging: !L.Browser.mobile }).fitBounds([[from.lat, from.lng], [to.lat, to.lng]], { padding: [36, 36], maxZoom: 16 });
      L.tileLayer(TILES, { attribution: CREDIT, maxZoom: 19 }).addTo(m);
      L.polyline([[from.lat, from.lng], [to.lat, to.lng]], { color: "#0b7a43", weight: 4, dashArray: "2 9", lineCap: "round" }).addTo(m);
      L.marker([from.lat, from.lng], { icon: pin(L, "food"), keyboard: false, title: "Restaurant" }).addTo(m);
      L.marker([to.lat, to.lng], { icon: pin(L, "home"), keyboard: false, title: "Your address" }).addTo(m);
      const bike = L.marker([from.lat, from.lng], { icon: pin(L, "rider"), keyboard: false, title: "Rider", zIndexOffset: 500 });
      rider.current = bike;
      const place = () => {
        const s = state.current;
        if (!s.moving) return bike.remove();
        const start = new Date(s.outAt).getTime();
        const done = Math.min(1, Math.max(0, (Date.now() - start) / Math.max(1, new Date(s.arrivesAt).getTime() - start)));
        bike.setLatLng([from.lat + (to.lat - from.lat) * done, from.lng + (to.lng - from.lng) * done]);
        if (m && !m.hasLayer(bike)) bike.addTo(m);
      };
      place();
      timer = setInterval(place, 500);
    });
    return () => { gone = true; clearInterval(timer); m?.remove(); rider.current = null; };
  }, [from.lat, from.lng, to.lat, to.lng]);

  return <div ref={box} className="map live" role="img" aria-label={moving ? "Map: your rider is on the way from the restaurant to you" : "Map: the restaurant and your address"} />;
}
