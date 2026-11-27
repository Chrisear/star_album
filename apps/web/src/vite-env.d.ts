/// <reference types="vite/client" />

declare const __LOCAL_DEMO_PHOTOS__: import('./features/v012/demoPhotos').V012DemoPhoto[] | null;
declare const __LOCAL_DEMO_RECOMMENDATIONS__: Partial<Record<string, string[]>>;

declare const __LOCAL_LIVE_SAMPLES__: {
  id: string;
  title: string;
  src: string;
  motionSrc: string;
  category: string;
  credit: string;
  local: true;
}[];
