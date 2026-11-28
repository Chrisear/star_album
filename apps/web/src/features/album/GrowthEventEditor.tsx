import { showDialog } from '../../lib/dialog';
import { useEffect, useRef, useState } from 'react';
import type { AlbumGroup, AlbumPhoto, AlbumPhotoPage, GrowthEvent, GrowthPhoto, GrowthPosterTheme } from '@core-engine/contracts';
import { api } from '../../lib/api';
import { growthPosterThemes, inferGrowthPosterTheme } from './growthPosterThemes';

function PhotoPicker({ initialMonth, selected, onAdd }: {
  initialMonth: string;
  selected: ReadonlySet<string>;
  onAdd: (photo: AlbumPhoto) => void;
}) {
  const [groups, setGroups] = useState<AlbumGroup[] | null>(null);
  const [request, setRequest] = useState<{ group: string; offset: number } | null>(null);
  const [page, setPage] = useState<AlbumPhotoPage>({ photos: [], nextOffset: null });
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.albumGroups('timeline', controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setGroups(result.groups);
        const group = result.groups.find(item => item.id === initialMonth) ?? result.groups[0];
        if (group) {
          setLoading(true);
          setRequest({ group: group.id, offset: 0 });
        }
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [initialMonth]);

  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    api.albumPhotos('timeline', request.group, request.offset, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setPage(previous => ({
          ...result,
          photos: request.offset ? [...previous.photos, ...result.photos] : result.photos,
        }));
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => {
        // Always clear the spinner: an aborted request used to leave loading=true
        // forever, which disabled every control and made the dialog look frozen.
        setLoading(false);
      });
    return () => controller.abort();
  }, [request]);

  function load(group: string, offset: number) {
    setError(false);
    setLoading(true);
    if (offset === 0) setPage({ photos: [], nextOffset: null });
    setRequest({ group, offset });
  }

  return (
    <section className="growth-picker" aria-label="从相册添加照片">
      {groups?.length ? <label>拍摄月份
        <select value={request?.group ?? ''} onChange={event => load(event.target.value, 0)}>
          {groups.map(group => <option key={group.id} value={group.id}>{group.label}</option>)}
        </select>
      </label> : null}
      {error && <p role="alert">读取照片失败。可以关闭并重新打开选片。</p>}
      {!error && (!groups || loading) && <p role="status">正在读取照片…</p>}
      {groups?.length === 0 && <p>当前索引中没有照片。</p>}
      <div className="growth-picker-grid">
        {page.photos.map(photo => (
          <button key={photo.id} type="button" disabled={selected.has(photo.id) || selected.size >= 100}
            onClick={() => onAdd(photo)}>
            <img src={photo.thumbnailUrl} alt="" loading="lazy" />
            <span>{photo.title}</span>
            {selected.has(photo.id) && <small>已选</small>}
          </button>
        ))}
      </div>
      {request && page.nextOffset !== null && !loading &&
        <button type="button" onClick={() => load(request.group, page.nextOffset!)}>更多照片</button>}
    </section>
  );
}

function today() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(value => String(value).padStart(2, '0')).join('-');
}

export function GrowthEventEditor({ event, onClose, onDone }: {
  event?: GrowthEvent;
  onClose: () => void;
  onDone: () => void;
}) {
  const [title, setTitle] = useState(event?.title ?? '');
  const [date, setDate] = useState(event?.date ?? today());
  const [description, setDescription] = useState(event?.description ?? '');
  const [photos, setPhotos] = useState<GrowthPhoto[]>(event?.photos ?? []);
  const [coverPhotoId, setCoverPhotoId] = useState<string | null>(event?.coverPhotoId ?? null);
  const [posterTheme, setPosterTheme] = useState<GrowthPosterTheme | null>(event?.posterTheme ?? null);
  const [picker, setPicker] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const initialMonth = event?.date.slice(0, 7) ?? '';
  const automaticTheme = inferGrowthPosterTheme(title, description);

  useEffect(() => { showDialog(dialog.current); }, []);

  async function save(remove = false) {
    setBusy(true);
    setError(false);
    try {
      if (remove && event) await api.deleteGrowthEvent(event.id, event.revision);
      else await api.saveGrowthEvent(event?.id, {
        title, date, description, coverPhotoId, posterTheme, photoIds: photos.map(photo => photo.id), revision: event?.revision ?? 0,
      });
      onDone();
    } catch {
      setError(true);
    } finally {
      // Never leave the dialog in a permanently busy state on a slow/flaky link.
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} className="album-preview growth-editor" aria-labelledby="growth-editor-title"
      onClose={onClose} onCancel={event => { if (busy) event.preventDefault(); }}>
      <div>
        <strong id="growth-editor-title">{event ? '编辑成长事件' : '插入成长事件'}</strong>
        <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>取消</button>
      </div>
      <form onSubmit={event => { event.preventDefault(); void save(); }}>
        <label>标题<input required maxLength={120} value={title} onChange={event => setTitle(event.target.value)} /></label>
        <label>日期<input required type="date" value={date} onChange={event => setDate(event.target.value)} /></label>
        <label>描述<textarea rows={4} maxLength={2000} value={description} onChange={event => setDescription(event.target.value)} /></label>
        <label>海报主题
          <select value={posterTheme ?? ''} disabled={busy} onChange={event => {
            setPosterTheme((event.target.value || null) as GrowthPosterTheme | null);
          }}>
            <option value="">自动匹配 · {automaticTheme?.label ?? '成长纪事'}</option>
            {growthPosterThemes.map(theme => <option key={theme.id} value={theme.id}>{theme.label}</option>)}
          </select>
        </label>
        <section aria-label="事件已选照片">
          <div className="growth-editor-photos-header">
            <strong>照片 · {photos.length} 张</strong>
            <button type="button" aria-expanded={picker} onClick={() => setPicker(value => !value)}>
              {picker ? '收起选片' : '添加照片'}
            </button>
          </div>
          {photos.length > 0 && <ul className="growth-editor-selection">
            {photos.map(photo => <li key={photo.id}>
              {photo.thumbnailUrl && <img src={photo.thumbnailUrl} alt="" />}
              <span className="growth-photo-name">{photo.title}</span>
              <span className="growth-photo-actions">
                <button type="button" disabled={busy || (!photo.previewUrl && coverPhotoId !== photo.id)}
                  aria-label={'设为封面：' + photo.title} aria-pressed={coverPhotoId === photo.id}
                  onClick={() => setCoverPhotoId(coverPhotoId === photo.id ? null : photo.id)}>
                  {coverPhotoId === photo.id ? '已设封面' : '设为封面'}
                </button>
                <button type="button" disabled={busy} aria-label={'移除照片：' + photo.title} onClick={() => {
                  setPhotos(items => items.filter(item => item.id !== photo.id));
                  if (coverPhotoId === photo.id) setCoverPhotoId(null);
                }}>移除</button>
              </span>
            </li>)}
          </ul>}
          {picker && <PhotoPicker initialMonth={initialMonth} selected={new Set(photos.map(photo => photo.id))}
            onAdd={photo => setPhotos(items => items.some(item => item.id === photo.id)
              ? items : [...items, { ...photo, available: true }])} />}
        </section>
        {error && <p role="alert">操作未保存。请检查输入；如果事件刚被更新，可以刷新后再试。</p>}
        {confirmDelete ? (
          <div key="confirm-delete" className="growth-editor-actions">
            <span>从成长时间线移除这个事件？</span>
            <button type="button" disabled={busy} onClick={() => setConfirmDelete(false)}>保留事件</button>
            <button type="button" disabled={busy} onClick={() => void save(true)}>确认删除</button>
          </div>
        ) : (
          <div key="edit-actions" className="growth-editor-actions">
            {event && <button type="button" disabled={busy} onClick={() => setConfirmDelete(true)}>删除事件</button>}
            <button type="submit" disabled={busy || !title.trim()}>保存事件</button>
          </div>
        )}
      </form>
    </dialog>
  );
}
