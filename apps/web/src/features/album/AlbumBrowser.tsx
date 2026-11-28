import { showDialog } from '../../lib/dialog';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { AlbumGroup, AlbumGroups, AlbumPhoto, AlbumPhotoPage, AlbumView } from '@core-engine/contracts';
import { api } from '../../lib/api';
import { GrowthStories } from './GrowthStories';
import { SlideshowTab } from './SlideshowTab';
import { cleanLabel } from './label';

const PlaceMap = lazy(() => import('./PlaceMap').then(module => ({ default: module.PlaceMap })));

type BrowseView = Exclude<AlbumView, 'themes'>;
type Tab = BrowseView | 'growth' | 'slideshow';

const tabs: { id: Tab; label: string }[] = [
  { id: 'timeline', label: '时间线' },
  { id: 'places', label: '地点' },
  { id: 'growth', label: '成长记录' },
  { id: 'slideshow', label: '循环展示' },
];

const views: { id: BrowseView; label: string; description: string }[] = [
  { id: 'timeline', label: '时间线', description: '按照片记录的拍摄月份浏览' },
  { id: 'places', label: '地点', description: '在地图上纵览足迹；点击地点放大地图，展开对应相册' },
];

function PhotoGroup({ view, group, onOpen }: {
  view: BrowseView;
  group: AlbumGroup;
  onOpen: (photo: AlbumPhoto) => void;
}) {
  const [page, setPage] = useState<AlbumPhotoPage>({ photos: [], nextOffset: 0 });
  const [request, setRequest] = useState({ offset: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.albumPhotos(view, group.id, request.offset, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setPage(previous => ({ ...result, photos: request.offset ? [...previous.photos, ...result.photos] : result.photos }));
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, group.id, request]);

  function load(offset: number) {
    setLoading(true);
    setError(false);
    setRequest({ offset });
  }

  return (
    <section aria-label={cleanLabel(group.label)} className="album-photos">
      <div className="album-section-title"><h2>{cleanLabel(group.label)}</h2><span>{group.count} 张</span></div>
      <div className="album-photo-grid">
        {page.photos.map(photo => (
          <button key={photo.id} className="album-photo" type="button" onClick={() => onOpen(photo)}>
            <img src={photo.thumbnailUrl} alt={photo.title} loading="lazy" decoding="async" />
            <span>{photo.title}</span>
            {photo.takenAt && <time dateTime={photo.takenAt}>{photo.takenAt.slice(0, 10)}</time>}
          </button>
        ))}
      </div>
      {loading && <p role="status">正在读取照片…</p>}
      {!loading && !error && !page.photos.length && <p>这个分组暂无照片。</p>}
      {error && <button type="button" className="album-load" onClick={() => load(request.offset)}>读取失败，重试</button>}
      {!loading && !error && page.nextOffset !== null &&
        <button type="button" className="album-load" onClick={() => load(page.nextOffset!)}>加载更多照片</button>}
    </section>
  );
}

export function AlbumBrowser() {
  const initialTab = (() => {
    const value = new URLSearchParams(location.search).get('tab');
    return tabs.some(item => item.id === value) ? value as Tab : 'timeline';
  })();
  const [tab, setTab] = useState<Tab>(initialTab);
  const [data, setData] = useState<AlbumGroups | null>(null);
  const [groupId, setGroupId] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [open, setOpen] = useState<AlbumPhoto | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const view: BrowseView = tab === 'timeline' || tab === 'places' ? tab : 'timeline';
  const activeView = views.find(item => item.id === view) ?? views[0];

  useEffect(() => {
    if (open) showDialog(dialog.current);
  }, [open]);

  function switchTab(next: Tab) {
    const url = new URL(location.href);
    if (next === 'timeline') url.searchParams.delete('tab');
    else url.searchParams.set('tab', next);
    history.replaceState(null, '', url);
    setTab(next);
    setData(null); setGroupId(null); setError(false);
  }

  useEffect(() => {
    if (tab !== 'timeline' && tab !== 'places') return;
    const controller = new AbortController();
    api.albumGroups(view, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setData(result);
        setGroupId(view === 'places' ? null : result.groups[0]?.id ?? null);
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [tab, view]);

  const group = data?.groups.find(item => item.id === groupId);
  return (
    <main className="album-browser">
      <header className={`album-heading${tab === 'growth' ? ' growth-heading' : ''}`}>
        <p>星环相册</p>
        <h1>{tab === 'growth' ? '成长记录' : tab === 'slideshow' ? '循环展示' : '照片档案'}</h1>
        <span>{tab === 'growth' ? '从一次散步，到值得留住的第一次。' : tab === 'slideshow' ? '为特别的日子挑选照片，循环播放。' : '从拍摄时间和地点重访照片'}</span>
      </header>
      <nav className="album-views" aria-label="照片浏览方式">
        {tabs.map(item => (
          <button key={item.id} type="button" aria-pressed={tab === item.id} onClick={() => {
            if (item.id === tab) return;
            switchTab(item.id);
          }}>{item.label}</button>
        ))}
      </nav>
      {tab === 'growth' ? <GrowthStories /> : tab === 'slideshow' ? <SlideshowTab /> : <>
      <p className="album-caption">{activeView.description}</p>
      {error && <p role="alert">照片档案服务暂时不可用。星环展示仍可使用。</p>}
      {!data && !error && <p role="status">正在读取相册索引…</p>}
      {data?.available === false && <p className="album-empty">还没有照片档案。请在本机生成索引并挂载到相册服务后刷新。</p>}
      {data?.available && (view === 'places' ? (
        <Suspense fallback={<p role="status">正在加载地图…</p>}>
          <PlaceMap groups={data.groups} selectedId={groupId} onSelect={setGroupId}
            renderAlbum={place => <PhotoGroup key={`places:${place.id}`} view="places" group={place} onOpen={setOpen} />} />
        </Suspense>
      ) : (
        <div className="album-layout">
          <aside className="album-groups" aria-label={activeView.label}>
            {data.groups.map(item => (
              <button key={item.id} type="button" aria-pressed={item.id === groupId} onClick={() => setGroupId(item.id)}>
                <img src={item.coverUrl} alt="" loading="lazy" decoding="async" />
                <span><strong>{cleanLabel(item.label)}</strong><small>{item.count} 张</small></span>
              </button>
            ))}
          </aside>
          {group && <PhotoGroup key={`${view}:${group.id}`} view={view} group={group} onOpen={setOpen} />}
        </div>
      ))}
      </>}
      <dialog ref={dialog} className="album-preview" onClose={() => setOpen(null)}>
        {open && <>
          <div><strong>{open.title}</strong><button type="button" onClick={() => dialog.current?.close()}>关闭</button></div>
          <img src={open.previewUrl} alt={open.title} />
          {open.takenAt && <time dateTime={open.takenAt}>{open.takenAt.replace('T', ' ')}</time>}
        </>}
      </dialog>
    </main>
  );
}
