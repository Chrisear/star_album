import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import type { GrowthEvent } from '@core-engine/contracts';
import { growthPosterThemes, inferGrowthPosterTheme } from './growthPosterThemes';
import './growthEventPoster.css';

const photosPerPage = 4;

function coverHue(image: HTMLImageElement) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 24;
  const context = canvas.getContext('2d');
  if (!context) return;

  try {
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
    const weights = Array<number>(12).fill(0);
    for (let i = 0; i < data.length; i += 4) {
      const [r, g, b, opacity] = data.subarray(i, i + 4);
      const lightest = Math.max(r, g, b);
      const chroma = lightest - Math.min(r, g, b);
      if (opacity < 128 || lightest < 48 || chroma < 32) continue;
      const degrees = Math.atan2(Math.sqrt(3) * (g - b), 2 * r - g - b) * 180 / Math.PI;
      weights[Math.round((degrees + 360) / 30) % weights.length] += chroma;
    }
    const peak = Math.max(...weights);
    return peak > 0 ? weights.indexOf(peak) * 30 : undefined;
  } catch {
    return undefined;
  }
}

export function GrowthEventPoster({ event, age, demo, inline = false }: {
  event: GrowthEvent; age?: string; demo: boolean; inline?: boolean;
}) {
  const availablePhotos = event.photos.filter(photo => photo.previewUrl);
  const manualCover = availablePhotos.find(photo => photo.id === event.coverPhotoId);
  const photos = manualCover ? [manualCover, ...availablePhotos.filter(photo => photo.id !== manualCover.id)] : availablePhotos;
  const coverUrl = photos[0]?.thumbnailUrl ?? photos[0]?.previewUrl;
  const [page, setPage] = useState(0);
  const [coverStyle, setCoverStyle] = useState<{ url: string; hue?: number; ratio: number }>();
  const [pageLead, setPageLead] = useState<{ url: string; ratio: number }>();
  const [saving, setSaving] = useState(false);
  const [screenshotStatus, setScreenshotStatus] = useState('');
  const book = useRef<HTMLElement>(null);
  const poster = useRef<HTMLElement>(null);
  const pageCount = Math.max(1, Math.ceil(photos.length / photosPerPage));
  const pageIndex = inline ? 0 : Math.min(page, pageCount - 1);
  const pageStart = pageIndex * photosPerPage;
  const pagePhotos = photos.slice(pageStart, pageStart + photosPerPage);
  const leadPhoto = pagePhotos[0];
  const leadUrl = (inline ? leadPhoto?.thumbnailUrl : undefined) ?? leadPhoto?.previewUrl;
  const theme = growthPosterThemes.find(preset => preset.id === event.posterTheme)
    ?? inferGrowthPosterTheme(event.title, event.description);

  useEffect(() => {
    if (inline || !coverUrl) return;
    const image = new Image();
    image.onload = () => setCoverStyle({ url: coverUrl, hue: coverHue(image), ratio: image.naturalWidth / image.naturalHeight });
    image.src = coverUrl;
    return () => { image.onload = null; };
  }, [coverUrl, inline]);

  const palette = coverStyle?.url === coverUrl ? coverStyle : undefined;
  const lead = pageLead?.url === leadUrl ? pageLead : undefined;
  const ratio = (pageIndex === 0 ? palette?.ratio : lead?.ratio) ?? 1.5;
  const portrait = ratio < .85;
  const themedCover = theme?.family === 'keepsake' || theme?.family === 'party';
  const featured = (pageIndex === 0 && (Boolean(manualCover) || themedCover)) || portrait || pagePhotos.length === 1 || pagePhotos.length === 3;
  const layout = !pagePhotos.length ? 'note' : featured ? 'feature' : 'scrapbook';
  const coverTint = palette?.hue ?? (photos.length ? 28 : 194);
  const difference = theme && palette?.hue !== undefined ? (palette.hue - theme.hue + 540) % 360 - 180 : 0;
  const style = {
    '--poster-hue': theme ? theme.hue + Math.max(-12, Math.min(12, difference * .25)) : coverTint,
    '--poster-cover-ratio': Math.max(.76, Math.min(1.9, ratio)),
  } as CSSProperties;

  function turnPage(offset: number) {
    setPage(pageIndex + offset);
    setScreenshotStatus('');
    book.current?.scrollIntoView({ block: 'start', behavior: 'instant' });
  }

  async function saveScreenshot() {
    const element = poster.current;
    if (!element || saving) return;
    setSaving(true);
    setScreenshotStatus('');
    try {
      const { toBlob } = await import('html-to-image');
      await Promise.all([document.fonts.ready, ...Array.from(element.querySelectorAll('img'), image => image.decode())]);
      if (!element.isConnected) return;
      const image = await toBlob(element, { pixelRatio: 2, skipFonts: true, style: { margin: '0' } });
      if (!image) throw new Error('Screenshot unavailable');
      if (!element.isConnected) return;

      const title = event.title.replace(/[<>:"/\\|?*]/g, '-').slice(0, 60).trim();
      const pageSuffix = pageCount > 1 ? ' 第 ' + (pageIndex + 1) + ' 页' : '';
      const url = URL.createObjectURL(image);
      const link = document.createElement('a');
      link.href = url;
      link.download = event.date + ' ' + title + pageSuffix + '.png';
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
      setScreenshotStatus('截图已生成');
    } catch {
      setScreenshotStatus('截图生成失败，请重试。');
    } finally {
      setSaving(false);
    }
  }

  function measureLead(image: HTMLImageElement) {
    if (!leadUrl) return;
    const ratio = image.naturalWidth / image.naturalHeight;
    if (pageIndex > 0) setPageLead({ url: leadUrl, ratio });
    else if (inline && !palette) setCoverStyle({ url: leadUrl, hue: coverHue(image), ratio });
  }

  return (
    <section ref={book} className="growth-poster-book">
      {!inline && <header className="growth-poster-tools">
        <section className="growth-poster-export" aria-label="海报截图">
          <span role="status">{screenshotStatus}</span>
          <button type="button" disabled={saving} onClick={() => void saveScreenshot()}>
            {saving ? '正在生成…' : '保存截图'}
          </button>
        </section>
        {pageCount > 1 && <nav className="growth-poster-pages" aria-label="海报翻页">
          <button type="button" disabled={saving || pageIndex === 0} onClick={() => turnPage(-1)}>上一页</button>
          <span aria-live="polite">第 {pageIndex + 1} / {pageCount} 页</span>
          <button type="button" disabled={saving || pageIndex === pageCount - 1} onClick={() => turnPage(1)}>下一页</button>
        </nav>}
      </header>}
      <article ref={poster} className="growth-poster" data-layout={layout} data-theme={theme?.id} data-family={theme?.family}
        aria-label="成长海报" style={style}>
        <header className="growth-poster-heading">
          <span className="growth-poster-kicker">{theme?.label ?? '成长纪事'}</span>
          <h2>{event.title}</h2>
          <span className="growth-poster-meta">
            <time className="growth-poster-date" dateTime={event.date}>{event.date.replaceAll('-', '.')}</time>
            {age && <span className="growth-poster-age">{age}</span>}
          </span>
          {theme ? <svg className="growth-poster-emblem" viewBox="0 0 48 48" fill="none" aria-hidden="true">
            <path d={theme.artwork} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg> : layout === 'scrapbook' && <svg className="growth-poster-kite" viewBox="0 0 100 108" fill="none" aria-hidden="true">
            <path d="M20 41 69 10 91 59 44 73Z" className="growth-poster-kite-paper" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
            <path d="m69 10-25 63M20 41l71 18" stroke="currentColor" strokeWidth="1.5" />
            <path d="M44 73c-12 4-24 10-22 17s17 3 15 10-16 7-28 4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeDasharray="3 4" />
            <path d="m12 24 9-1M17 19l-1 10M80 81l10 3m-3-6-4 9" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>}
        </header>

        {pagePhotos.length > 0 ? (
          <section className="growth-poster-photos" data-featured={featured || undefined}
            data-portrait={portrait || undefined} data-count={pagePhotos.length} aria-label="海报照片">
            {pagePhotos.map((photo, index) => (
              <figure key={photo.id}>
                <img src={(inline ? photo.thumbnailUrl : undefined) ?? photo.previewUrl} alt={photo.title} decoding="async"
                  loading={inline ? 'lazy' : undefined}
                  onLoad={index === 0 ? ({ currentTarget }) => measureLead(currentTarget) : undefined} />
                <figcaption>{photo.title}</figcaption>
              </figure>
            ))}
          </section>
        ) : <span className="growth-poster-mark" aria-hidden="true">✦</span>}

        <footer className="growth-poster-footer">
          {pageIndex === 0 && event.description && <p>{event.description}</p>}
          <span className="growth-poster-signature"><span aria-hidden="true">✦</span> 星环相册</span>
        </footer>
      </article>
    </section>
  );
}
