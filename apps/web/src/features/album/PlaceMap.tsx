import { useEffect, useRef, useState, type ReactNode } from 'react';
import * as L from 'leaflet';
import { feature } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import worldData from 'world-atlas/countries-50m.json';
import type { AlbumGroup } from '@core-engine/contracts';
import { cleanLabel } from './label';
import 'leaflet/dist/leaflet.css';
import './placeMap.css';

type LocatedGroup = AlbumGroup & { latitude: number; longitude: number };
type Props = {
  groups: AlbumGroup[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  renderAlbum: (group: AlbumGroup) => ReactNode;
};
const world = worldData as unknown as Topology<{ countries: GeometryCollection<{ name: string }> }>;
const countries = feature(world, world.objects.countries);

function located(group: AlbumGroup): group is LocatedGroup {
  return typeof group.latitude === 'number' && typeof group.longitude === 'number'
    && Number.isFinite(group.latitude) && Number.isFinite(group.longitude)
    && Math.abs(group.latitude) <= 90 && Math.abs(group.longitude) <= 180;
}
const shortLabel = cleanLabel;
function placeKind(group: AlbumGroup) {
  return located(group) ? (group.coordinateSource === 'demo' ? '地图地点' : '照片 GPS 地点') : '无坐标相册';
}
function motion() { return !window.matchMedia('(prefers-reduced-motion: reduce)').matches; }

export function PlaceMap({ groups, selectedId, onSelect, renderAlbum }: Props) {
  const canvas = useRef<HTMLDivElement>(null);
  const instance = useRef<L.Map | null>(null);
  const points = useRef<L.LayerGroup | null>(null);
  const [online, setOnline] = useState(false);
  const [tileError, setTileError] = useState(false);
  const [camera, setCamera] = useState({ zoom: 3, lat: 30, lng: 108 });
  const selected = groups.find(group => group.id === selectedId);
  const locations = groups.filter(located);
  const unlocated = groups.filter(group => !located(group));
  const total = groups.reduce((sum, group) => sum + group.count, 0);

  function fitOverview(map: L.Map, animate = true) {
    map.stop();
    if (locations.length) {
      map.fitBounds(L.latLngBounds(locations.map(group => [group.latitude, group.longitude] as L.LatLngTuple)), {
        padding: [72, 64], maxZoom: locations.length === 1 ? 5 : 6, animate: animate && motion(),
      });
    } else map.setView([30, 108], 3, { animate: animate && motion() });
  }
  function overview() {
    onSelect(null);
    requestAnimationFrame(() => {
      const map = instance.current;
      if (map) { map.invalidateSize({ pan: false }); fitOverview(map); }
    });
  }

  useEffect(() => {
    if (!canvas.current) return;
    const map = L.map(canvas.current, {
      center: [30, 108], zoom: 3, minZoom: 2, maxZoom: 18,
      zoomControl: false, scrollWheelZoom: false, attributionControl: true,
      maxBounds: [[-85, -180], [85, 180]], maxBoundsViscosity: .8,
    });
    instance.current = map;
    map.attributionControl.setPrefix(false);
    map.attributionControl.addAttribution('<a href="https://www.naturalearthdata.com/about/terms-of-use/" target="_blank" rel="noreferrer">Natural Earth · 公有领域地理底图</a>');
    L.control.zoom({ position: 'bottomright', zoomInTitle: '放大地图', zoomOutTitle: '缩小地图' }).addTo(map);
    map.createPane('offline-land').style.zIndex = '150';
    L.geoJSON(countries, {
      pane: 'offline-land', interactive: false,
      style: { color: '#537883', weight: .7, fillColor: '#203d46', fillOpacity: 1, opacity: .85 },
    }).addTo(map);
    for (let lat = -60; lat <= 80; lat += 20) {
      L.polyline([[lat, -180], [lat, 180]], { pane: 'offline-land', interactive: false, color: '#68909b', weight: .5, opacity: .2, dashArray: '3 7' }).addTo(map);
    }
    for (let lng = -180; lng <= 180; lng += 30) {
      L.polyline([[-85, lng], [85, lng]], { pane: 'offline-land', interactive: false, color: '#68909b', weight: .5, opacity: .2, dashArray: '3 7' }).addTo(map);
    }
    points.current = L.layerGroup().addTo(map);
    const resize = new ResizeObserver(() => map.invalidateSize({ pan: false }));
    resize.observe(canvas.current);
    return () => { resize.disconnect(); points.current = null; instance.current = null; map.remove(); };
  }, []);

  useEffect(() => {
    const map = instance.current;
    if (!map || !online) return;
    let active = true;
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>',
      maxZoom: 19, crossOrigin: true,
    }).addTo(map);
    tiles.on('tileerror', () => { if (active) { setTileError(true); setOnline(false); } });
    return () => { active = false; tiles.remove(); };
  }, [online]);

  useEffect(() => {
    const map = instance.current;
    const layer = points.current;
    if (!map || !layer) return;
    function refresh() {
      if (!map || !layer) return;
      layer.clearLayers();
      // Nearby places aggregate visually at overview scale; individual places stay
      // accessible through the named cards, with no photo coordinates moved.
      const clusters: { members: LocatedGroup[]; point: L.Point }[] = [];
      for (const group of locations) {
        const point = map.latLngToContainerPoint([group.latitude, group.longitude]);
        const cluster = clusters.find(item => item.point.distanceTo(point) < 62);
        if (cluster) {
          const n = cluster.members.length;
          cluster.point = L.point((cluster.point.x * n + point.x) / (n + 1), (cluster.point.y * n + point.y) / (n + 1));
          cluster.members.push(group);
        } else clusters.push({ members: [group], point });
      }
      for (const cluster of clusters) {
        const members = cluster.members;
        const first = members[0];
        const count = members.reduce((sum, group) => sum + group.count, 0);
        const wrapper = document.createElement('div');
        wrapper.className = 'place-pin-content';
        const image = document.createElement('img'); image.src = first.coverUrl; image.alt = ''; image.loading = 'lazy';
        const badge = document.createElement('strong'); badge.textContent = String(count);
        const label = document.createElement('span');
        label.textContent = members.length > 1 ? `${members.length} 个地点` : shortLabel(first.label);
        wrapper.append(image, badge, label);
        const focused = members.some(group => group.id === selectedId);
        const icon = L.divIcon({ html: wrapper, className: `place-photo-marker${focused ? ' is-selected' : ''}${members.length > 1 ? ' is-cluster' : ''}`, iconSize: [54, 72], iconAnchor: [27, 60] });
        const position = members.length === 1 ? L.latLng(first.latitude, first.longitude) : map.containerPointToLatLng(cluster.point);
        const marker = L.marker(position, { icon, title: label.textContent, keyboard: true, zIndexOffset: focused ? 1000 : 0 }).addTo(layer);
        const element = marker.getElement();
        element?.setAttribute('aria-label', `${members.length > 1 ? members.length + '个地点' : first.label}，${count}张照片，点击放大地图并查看相册`);
        element?.setAttribute('aria-pressed', String(focused));
        marker.on('click', () => {
          if (members.length === 1) { onSelect(first.id); return; }
          if (map.getZoom() < 11) {
            map.flyToBounds(L.latLngBounds(members.map(group => [group.latitude, group.longitude] as L.LatLngTuple)), { padding: [70, 70], maxZoom: 12, animate: motion(), duration: .7 });
          } else {
            const list = document.createElement('div'); list.className = 'place-cluster-choices';
            for (const group of members) {
              const button = document.createElement('button'); button.type = 'button'; button.textContent = `${shortLabel(group.label)} · ${group.count}张`;
              button.onclick = () => { map.closePopup(); onSelect(group.id); }; list.append(button);
            }
            L.popup().setLatLng(position).setContent(list).openOn(map);
          }
        });
        element?.addEventListener('keydown', event => { if (event.key === ' ') { event.preventDefault(); marker.fire('click'); } });
      }
      const center = map.getCenter(); setCamera({ zoom: map.getZoom(), lat: center.lat, lng: center.lng });
    }
    refresh();
    map.on('moveend zoomend', refresh);
    return () => { map.off('moveend zoomend', refresh); layer.clearLayers(); };
  }, [groups, selectedId, onSelect]);

  useEffect(() => {
    const map = instance.current;
    if (!map) return;
    const frame = requestAnimationFrame(() => {
      map.invalidateSize({ pan: false }); map.stop();
      if (selected && located(selected)) {
        map.flyTo([selected.latitude, selected.longitude], online ? 12 : 8, { animate: motion(), duration: .75 });
      } else fitOverview(map, !!selectedId);
    });
    return () => cancelAnimationFrame(frame);
  }, [groups, selectedId, online]);

  return (
    <section className="place-browser" aria-label="地点地图相册">
      <div className="place-toolbar">
        <div><strong>{selected ? shortLabel(selected.label) : '地点纵览'}</strong><span>{locations.length} 个地图地点 · {total} 张照片</span></div>
        <button type="button" className="place-overview" aria-pressed={!selectedId} onClick={overview}>⌖ 纵览</button>
      </div>
      <div className={`place-layout${selected ? ' has-album' : ''}`}>
        <div className="place-map-stage">
          <div ref={canvas} className="place-map-canvas" aria-label="可缩放地点地图" data-map-zoom={camera.zoom} data-map-center={`${camera.lat.toFixed(5)},${camera.lng.toFixed(5)}`} data-map-mode={selected ? (located(selected) ? 'focused' : 'unlocated') : 'overview'} />
          {!locations.length && <div className="place-empty-map"><strong>还没有可定位的照片</strong><span>有 GPS 的照片会出现在这里；没有坐标的照片仍可在下方相册查看。</span></div>}
          <div className="place-map-hint">{selected && located(selected) ? '已放大此地点 · 点击纵览返回全部地点' : '点击地图上的照片标记，放大地点并展开相册'}</div>
        </div>
        {selected && <aside className="place-album-panel" aria-label="此地点的相册列表">
          <div className="place-album-toolbar"><span>{placeKind(selected)}</span><button type="button" onClick={overview} aria-label="收起地点相册并返回纵览">收起 ✕</button></div>
          {renderAlbum(selected)}
        </aside>}
      </div>
      <div className="place-bottom-bar">
        <output aria-live="polite">{selected ? `正在查看：${shortLabel(selected.label)}，${selected.count}张照片` : '纵览 · 选择一个地点开始回看'}</output>
        <label title="开启后将联网向 OpenStreetMap 请求当前区域的地图；照片不会上传。"><input type="checkbox" checked={online} onChange={event => { setTileError(false); setOnline(event.target.checked); }} />街道底图（联网）</label>
      </div>
      {tileError && <p className="place-map-error" role="status">在线底图暂不可用，已保留离线地图和全部相册。</p>}
      <div className="place-cards" aria-label="地点相册快捷选择">
        {groups.map(group => <button type="button" key={group.id} className={`place-card${selectedId === group.id ? ' is-active' : ''}`} aria-pressed={selectedId === group.id} onClick={() => onSelect(group.id)}>
          <img src={group.coverUrl} alt="" loading="lazy" /><span><strong>{shortLabel(group.label)}</strong><small>{group.count} 张照片 · {placeKind(group)}</small></span>
        </button>)}
      </div>
      {!!unlocated.length && !!locations.length && <p className="place-unlocated-note">未记录地点的照片不会在地图上猜测位置，可从上方“未记录地点”相册查看。</p>}
    </section>
  );
}
