import { useEffect, useState } from 'react';
import { AlbumBrowser } from '../features/album/AlbumBrowser';
import { V012Workspace } from '../features/v012/V012Workspace';
import '../features/album/album.css';

type DisplayMode = 'ring' | 'album';

export default function App() {
  const [mode, setMode] = useState<DisplayMode>(() =>
    new URLSearchParams(window.location.search).get('mode') === 'album' ? 'album' : 'ring');
  const [ringMounted, setRingMounted] = useState(mode === 'ring');

  useEffect(() => {
    document.body.classList.toggle('album-mode', mode === 'album');
    return () => document.body.classList.remove('album-mode');
  }, [mode]);

  function switchMode(next: DisplayMode) {
    const url = new URL(window.location.href);
    if (next === 'album') url.searchParams.set('mode', 'album');
    else url.searchParams.delete('mode');
    window.history.replaceState(null, '', url);
    if (next === 'ring') setRingMounted(true);
    setMode(next);
  }

  return (
    <>
      <nav className="display-switch" aria-label="展示模式">
        <button type="button" aria-pressed={mode === 'ring'} onClick={() => switchMode('ring')}>星环展示</button>
        <button type="button" aria-pressed={mode === 'album'} onClick={() => switchMode('album')}>相册浏览</button>
      </nav>
      {ringMounted && <div hidden={mode !== 'ring'}><V012Workspace /></div>}
      {mode === 'album' && <AlbumBrowser />}
    </>
  );
}
