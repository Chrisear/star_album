import { useState } from 'react';
import type { AlbumPhoto, SlideshowConfig } from '@core-engine/contracts';
import { SlideshowManager } from './SlideshowManager';
import { SlideshowPlayer } from './SlideshowPlayer';

/** Standalone tab: curate a playlist, then play it fullscreen. */
export function SlideshowTab() {
  const [config, setConfig] = useState<SlideshowConfig | null>(null);
  const [items, setItems] = useState<AlbumPhoto[]>([]);
  const [playing, setPlaying] = useState(false);

  if (playing && config) {
    return <SlideshowPlayer config={config} items={items} onExit={() => setPlaying(false)} />;
  }
  return <SlideshowManager
    onPlay={(selectedConfig, selectedItems) => {
      setConfig(selectedConfig);
      setItems(selectedItems);
      setPlaying(true);
    }} />;
}
