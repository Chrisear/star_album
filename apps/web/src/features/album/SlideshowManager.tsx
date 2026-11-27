import { useEffect, useMemo, useState } from 'react';
import { DEFAULT_SLIDESHOW, type AlbumPhoto, type SlideshowConfig, type SlideshowState } from '@core-engine/contracts';
import { api } from '../../lib/api';
import './slideshow.css';

type Props = {
  onClose?: () => void;
  onPlay: (config: SlideshowConfig, items: AlbumPhoto[]) => void;
};

export function SlideshowManager({ onClose, onPlay }: Props) {
  const [state, setState] = useState<SlideshowState | null>(null);
  const [config, setConfig] = useState<SlideshowConfig>(DEFAULT_SLIDESHOW);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [query, setQuery] = useState('');
  const [dragging, setDragging] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.slideshow(controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setState(result);
      setConfig(result.config);
    }).catch(() => { if (!controller.signal.aborted) setError('无法读取展示片单，请稍后重试。'); });
    return () => controller.abort();
  }, []);

  // Full catalogue for choosing; all photos the current library reports.
  const [allPhotos, setAllPhotos] = useState<AlbumPhoto[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    api.slideshowCatalog(controller.signal).then(result => setAllPhotos(result.photos)).catch(() => {});
    return () => controller.abort();
  }, []);

  const library = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return needle ? allPhotos.filter(item => item.title.toLowerCase().includes(needle)) : allPhotos;
  }, [allPhotos, query]);

  const selected = config.photoIds;
  const selectedItems = selected.map(id => allPhotos.find(p => p.id === id)).filter(Boolean) as AlbumPhoto[];
  const estimated = Math.round(selectedItems.length * config.intervalSeconds / 60 * 10) / 10;

  function toggle(id: string) {
    setConfig(previous => ({ ...previous,
      photoIds: previous.photoIds.includes(id)
        ? previous.photoIds.filter(item => item !== id)
        : [...previous.photoIds, id],
    }));
  }
  function move(from: string, to: string) {
    if (from === to) return;
    setConfig(previous => {
      const ids = [...previous.photoIds];
      const fromIndex = ids.indexOf(from);
      const toIndex = ids.indexOf(to);
      if (fromIndex < 0 || toIndex < 0) return previous;
      ids.splice(fromIndex, 1);
      ids.splice(toIndex, 0, from);
      return { ...previous, photoIds: ids };
    });
  }
  async function save() {
    setSaving(true); setMessage(''); setError('');
    try {
      const result = await api.saveSlideshow(config);
      setConfig(previous => ({ ...previous, revision: result.revision }));
      setMessage('片单已保存。');
    } catch {
      setError('保存失败，请确认服务可写后重试。');
    } finally { setSaving(false); }
  }
  function play() {
    if (!selectedItems.length) { setError('请先选择至少一张照片。'); return; }
    onPlay(config, selectedItems);
  }

  return (
    <section className="slideshow-manager" aria-label="循环展示管理">
      <header className="slideshow-manager-head">
        <div><small>周岁宴 · 循环展示</small><h2>挑选照片</h2><p>勾选照片加入片单。用上移、下移按钮或拖动调整顺序。</p></div>
        {onClose && <button type="button" className="album-load" onClick={onClose}>返回成长记录</button>}
      </header>

      {!state && !error && <p role="status">正在读取片单…</p>}
      {error && <p role="alert" className="slideshow-error">{error}</p>}
      {message && <p role="status" className="slideshow-ok">{message}</p>}

      {state && <>
        {!state.libraryAvailable && <p className="slideshow-warn">当前没有可用的照片档案，请先在本地生成索引。</p>}
        <div className="slideshow-layout">
          <div className="slideshow-catalog">
            <label className="slideshow-search">搜索照片<input value={query} onChange={event => setQuery(event.target.value)} placeholder="按标题筛选" /></label>
            <div className="slideshow-grid">
              {library.map(item => (
                <button type="button" key={item.id} className={`slideshow-photo${selected.includes(item.id) ? ' is-selected' : ''}`}
                  aria-pressed={selected.includes(item.id)} onClick={() => toggle(item.id)}>
                  <img src={item.thumbnailUrl} alt="" loading="lazy" />
                  <span>{item.title}</span>
                  <small>{selected.includes(item.id) ? '已加入' : '点击加入'}</small>
                </button>
              ))}
              {!library.length && <p>没有匹配的照片。</p>}
            </div>
          </div>

          <aside className="slideshow-panel">
            <h3>播放顺序 <span>{selected.length} 张 · 约 {estimated} 分钟</span></h3>
            {selectedItems.length ? <ol className="slideshow-order">
              {selectedItems.map((item, index) => (
                <li key={item.id} draggable
                  onDragStart={() => setDragging(item.id)}
                  onDragOver={event => event.preventDefault()}
                  onDrop={() => { if (dragging) move(dragging, item.id); setDragging(null); }}>
                  <img src={item.thumbnailUrl} alt="" />
                  <span>{item.title}</span>
                  <div className="slideshow-order-actions">
                    <button type="button" disabled={index === 0} onClick={() => move(item.id, selectedItems[index - 1].id)}
                      aria-label={`上移 ${item.title}`} title="上移">↑</button>
                    <button type="button" disabled={index === selectedItems.length - 1} onClick={() => move(item.id, selectedItems[index + 1].id)}
                      aria-label={`下移 ${item.title}`} title="下移">↓</button>
                    <button type="button" className="slideshow-order-remove" onClick={() => toggle(item.id)} aria-label={`移除 ${item.title}`} title="移除">✕</button>
                  </div>
                </li>
              ))}
            </ol> : <p className="slideshow-muted">还没有选片，从左侧勾选照片。</p>}

            <fieldset className="slideshow-settings">
              <legend>播放设置</legend>
              <label>每页秒数<input type="number" min={1} max={120} value={config.intervalSeconds}
                onChange={event => setConfig({ ...config, intervalSeconds: Number(event.target.value) || 6 })} /></label>
              <label><input type="checkbox" checked={config.kenBurns} onChange={event => setConfig({ ...config, kenBurns: event.target.checked })} />慢推近效果</label>
              <label><input type="checkbox" checked={config.showIntro} onChange={event => setConfig({ ...config, showIntro: event.target.checked })} />开场标题卡</label>
              <label>开场主标题<input value={config.introTitle} maxLength={120} onChange={event => setConfig({ ...config, introTitle: event.target.value })} /></label>
              <label>开场副标题<input value={config.introSubtitle} maxLength={200} onChange={event => setConfig({ ...config, introSubtitle: event.target.value })} /></label>
              <label><input type="checkbox" checked={config.showOutro} onChange={event => setConfig({ ...config, showOutro: event.target.checked })} />结尾标题卡</label>
              <label>结尾主标题<input value={config.outroTitle} maxLength={120} onChange={event => setConfig({ ...config, outroTitle: event.target.value })} /></label>
              <label>结尾副标题<input value={config.outroSubtitle} maxLength={200} onChange={event => setConfig({ ...config, outroSubtitle: event.target.value })} /></label>
              <label><input type="checkbox" checked={config.muted} onChange={event => setConfig({ ...config, muted: event.target.checked })} />视频默认静音</label>
              {state.availableMusic.length > 0 && <>
                <label><input type="checkbox" checked={config.musicEnabled} onChange={event => setConfig({ ...config, musicEnabled: event.target.checked })} />循环播放背景音乐</label>
                <label>音乐文件<select value={config.musicUrl ?? ''} onChange={event => setConfig({ ...config, musicUrl: event.target.value })}>
                  {state.availableMusic.map(item => <option key={item.url} value={item.url}>{item.name}</option>)}
                </select></label>
              </>}
              {!state.availableMusic.length && <p className="slideshow-muted">将授权音频放入 state/slideshow/music/ 后，这里会自动出现音乐选项。</p>}
            </fieldset>

            <div className="slideshow-actions">
              <button type="button" className="album-load" onClick={save} disabled={saving}>{saving ? '保存中…' : '保存片单'}</button>
              <button type="button" className="slideshow-play" onClick={play}>开始播放</button>
            </div>
          </aside>
        </div>
      </>}
    </section>
  );
}
