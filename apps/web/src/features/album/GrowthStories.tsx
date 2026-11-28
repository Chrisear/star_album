import { showDialog } from '../../lib/dialog';
import { Fragment, useEffect, useRef, useState } from 'react';
import type { GrowthEvent, GrowthEvents } from '@core-engine/contracts';
import { api } from '../../lib/api';
import { GrowthEventEditor } from './GrowthEventEditor';
import { GrowthEventPoster } from './GrowthEventPoster';
import './growthStories.css';

const demoBirthday = '2024-07-18';

function ageInMonths(date: string) {
  const [year, month, day] = date.split('-').map(Number);
  const [birthYear, birthMonth, birthDay] = demoBirthday.split('-').map(Number);
  return (year - birthYear) * 12 + month - birthMonth - Number(day < birthDay);
}

function ageLabel(date: string) {
  const months = ageInMonths(date);
  if (months < 0) return '出生前';
  const years = Math.floor(months / 12);
  if (!years) return months ? months + ' 个月' : '出生';
  return years + ' 岁' + (months % 12 ? ' ' + months % 12 + ' 个月' : '');
}

function period(date: string, demo: boolean) {
  if (!demo) return date.slice(0, 4) + ' 年';
  const age = Math.floor(ageInMonths(date) / 12);
  if (age < 0) return '出生前';
  return age === 0 ? '0–1 岁' : age + ' 岁';
}

export function GrowthStories() {
  const [data, setData] = useState<GrowthEvents | null>(null);
  const [request, setRequest] = useState(0);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState<string | null>(null);
  const [open, setOpen] = useState<GrowthEvent | null>(null);
  const [editor, setEditor] = useState<{ event?: GrowthEvent } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.growthEvents(controller.signal)
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [request]);

  useEffect(() => {
    if (open) showDialog(dialog.current);
  }, [open]);

  function refresh() {
    setData(null);
    setError(false);
    setRequest(value => value + 1);
  }

  const events = data?.events ?? [];
  const demo = data?.demo ?? false;
  const filters = [...new Set(events.map(event => period(event.date, demo)))];
  const visible = events.filter(event => filter === null || period(event.date, demo) === filter);

  return (
    <section className="growth-stories" aria-label="成长故事">
      <div className="growth-stories-intro">
        <div>
          <small>成长故事</small>
          <h2>成长时间线</h2>
          <p>按日期浏览成长海报，点击海报可翻页、查看照片或编辑事件。</p>
        </div>
        <button type="button" className="album-load growth-insert" onClick={() => setEditor({})}>插入事件</button>
      </div>
      {!data && !error && <p role="status">正在读取成长故事…</p>}
      {error && <button type="button" className="album-load" onClick={refresh}>读取失败，重试</button>}
      {data && !events.length &&
        <p className="album-empty">{data.ready ? '暂无成长事件，可以手动插入。' : '请生成本地照片索引，或手动插入事件。'}</p>}
      {filters.length > 0 && (
        <nav className="growth-ages" aria-label={demo ? '按年龄筛选' : '按年份筛选'}>
          <button type="button" aria-pressed={filter === null} onClick={() => setFilter(null)}>全部</button>
          {filters.map(item => (
            <button key={item} type="button" aria-pressed={filter === item} onClick={() => setFilter(item)}>{item}</button>
          ))}
        </nav>
      )}
      {visible.length > 0 && <ol className="growth-timeline">
        {visible.map((event, index) => {
          const months = demo ? ageInMonths(event.date) : -1;
          const inInfancy = months >= 0 && months < 12;
          const startsMonth = inInfancy && (index === 0 || ageInMonths(visible[index - 1].date) !== months);
          return (
            <Fragment key={event.id}>
              {startsMonth && <li className="growth-month-divider"><h3>{months} 个月</h3></li>}
              <li className="growth-event">
                <div className="growth-event-date">
                  {demo && !inInfancy && <strong>{ageLabel(event.date)}</strong>}
                  <time dateTime={event.date}>{event.date.replaceAll('-', '.')}</time>
                </div>
                <div className="growth-event-body">
                  <GrowthEventPoster event={event} age={demo ? ageLabel(event.date) : undefined} demo={demo} inline />
                  <button type="button" className="growth-event-open" aria-label={'打开海报：' + event.title}
                    aria-haspopup="dialog" onClick={() => setOpen(event)} />
                </div>
              </li>
            </Fragment>
          );
        })}
      </ol>}
      <dialog ref={dialog} className="album-preview growth-story-preview" aria-label={open?.title} onClose={() => setOpen(null)}>
        {open && <>
          <div><strong>成长海报</strong><button type="button" onClick={() => dialog.current?.close()}>关闭</button></div>
          <GrowthEventPoster event={open} age={demo ? ageLabel(open.date) : undefined} demo={demo} />
          {open.photos.length > 0 && <details className="growth-story-gallery" key={open.id}>
            <summary>全部照片 · {open.photos.length} 张</summary>
            <section aria-label="事件照片" className="growth-story-photos">
              {open.photos.map(photo => photo.previewUrl
                ? <img key={photo.id} src={photo.previewUrl} alt={photo.title} loading="lazy" decoding="async" />
                : <span key={photo.id} className="growth-missing">{photo.title} · 暂未同步</span>)}
            </section>
          </details>}
          <button type="button" onClick={() => {
            dialog.current?.close();
            setEditor({ event: open });
          }}>编辑事件</button>
        </>}
      </dialog>
      {editor && <GrowthEventEditor event={editor.event} onClose={() => setEditor(null)} onDone={() => {
        setEditor(null);
        setFilter(null);
        refresh();
      }} />}
    </section>
  );
}
