import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { AlbumPhoto, SlideshowConfig } from '@core-engine/contracts';
import './slideshow.css';

type Props = {
  config: SlideshowConfig;
  items: AlbumPhoto[];
  onExit: () => void;
};

type Card =
  | { type: 'title'; key: string; title: string; subtitle: string }
  | { type: 'photo'; key: string; photo: AlbumPhoto };

function buildCards(config: SlideshowConfig, items: AlbumPhoto[]): Card[] {
  const cards: Card[] = [];
  if (config.showIntro) cards.push({ type: 'title', key: 'intro', title: config.introTitle, subtitle: config.introSubtitle });
  items.forEach(photo => cards.push({ type: 'photo', key: photo.id, photo }));
  if (config.showOutro) cards.push({ type: 'title', key: 'outro', title: config.outroTitle, subtitle: config.outroSubtitle });
  return cards;
}

export function SlideshowPlayer({ config, items, onExit }: Props) {
  const cards = useMemoCards(config, items);
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [controls, setControls] = useState(true);
  const hiddenTimer = useRef<number | null>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const card = cards[index];

  const next = useCallback(() => setIndex(previous => (previous + 1) % cards.length), [cards.length]);
  const previous = useCallback(() => setIndex(value => (value - 1 + cards.length) % cards.length), [cards.length]);

  // Auto advance. Photo cards use the configured interval; video cards play to
  // their own duration. Title cards use a shorter, fixed beat.
  useEffect(() => {
    if (paused || cards.length <= 1) return;
    const card = cards[index];
    // Video cards advance on their own onEnded/onError; no timer to avoid double-skip.
    if (card.type === 'photo' && card.photo.mediaType === 'video') return;
    let delay = config.intervalSeconds * 1000;
    if (card.type === 'title') delay = Math.max(2500, config.intervalSeconds * 1000);
    const timer = window.setTimeout(next, delay);
    return () => window.clearTimeout(timer);
  }, [index, cards, config.intervalSeconds, next, paused]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (paused) video.pause();
    else void video.play().catch(() => { /* browser may require a gesture */ });
  }, [card, paused]);

  // Keyboard control.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onExit();
      else if (event.key === ' ') { event.preventDefault(); setPaused(value => !value); }
      else if (event.key === 'ArrowRight') next();
      else if (event.key === 'ArrowLeft') previous();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [next, previous, onExit]);

  // Background music: loop, honour config, start on first user interaction.
  useEffect(() => {
    const audio = audioRef.current;
    if (audio) void audio.play().catch(() => { /* browser may require a gesture */ });
  }, [config.musicUrl, config.musicEnabled]);

  function wake() {
    setControls(true);
    if (hiddenTimer.current) window.clearTimeout(hiddenTimer.current);
    hiddenTimer.current = window.setTimeout(() => setControls(false), 4000);
  }
  useEffect(() => { wake(); return () => { if (hiddenTimer.current) window.clearTimeout(hiddenTimer.current); }; }, []);

  const media = card.type === 'photo' ? card.photo : null;

  return (
    <div className="slideshow-stage" onMouseMove={wake} onClick={wake}>
      {card.type === 'title' ? (
        <div className="slideshow-title-card" data-card={card.key}>
          <div className="slideshow-title-glow" />
          <h1>{card.title}</h1>
          {card.subtitle && <p>{card.subtitle}</p>}
        </div>
      ) : media?.mediaType === 'video' && media.videoUrl ? (
        <video key={media.id} ref={videoRef} className="slideshow-image"
          src={media.videoUrl} autoPlay={!paused} preload="auto" muted={config.muted} playsInline
          onEnded={event => {
            if (cards.length > 1) { next(); return; }
            const video = event.currentTarget;
            video.currentTime = 0;
            if (!paused) void video.play().catch(() => { /* browser may require a gesture */ });
          }} onError={next} />
      ) : (
        <img key={media!.id} className={`slideshow-image${config.kenBurns ? ' ken-burns' : ''}`}
          src={media!.previewUrl} alt={media!.title} onError={next} />
      )}

      {config.musicUrl && config.musicEnabled && <audio ref={audioRef} src={config.musicUrl} preload="auto" onEnded={event => {
        const audio = event.currentTarget;
        audio.currentTime = 0;
        void audio.play().catch(() => { /* browser may require a gesture */ });
      }} />}

      <div className={`slideshow-controls${controls ? ' is-visible' : ''}`}>
        <button type="button" onClick={previous} aria-label="上一张">‹</button>
        <button type="button" onClick={() => setPaused(value => !value)} aria-label={paused ? '继续' : '暂停'}>{paused ? '▶' : '❚❚'}</button>
        <button type="button" onClick={next} aria-label="下一张">›</button>
        <span>{index + 1} / {cards.length}</span>
        {config.musicUrl && config.musicEnabled && <button type="button" onClick={() => {
          const audio = audioRef.current; if (!audio) return;
          if (audio.paused || audio.muted) {
            audio.muted = false;
            void audio.play().catch(() => { /* this audio may be unavailable */ });
          } else audio.muted = true;
        }} aria-label="音乐开关">♪</button>}
        <button type="button" onClick={onExit} aria-label="退出展示">退出</button>
      </div>
      {paused && <div className="slideshow-paused">已暂停 · 按空格继续</div>}
    </div>
  );
}

// Stable local wrapper so the cards recompute only when inputs change.
function useMemoCards(config: SlideshowConfig, items: AlbumPhoto[]) {
  return useMemo(() => buildCards(config, items), [config, items]);
}
