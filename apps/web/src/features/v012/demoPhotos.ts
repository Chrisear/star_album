export type V012DemoPhoto = {
  id: string; title: string; filename?: string; category?: string; sourceUrl?: string; license?: string; licenseUrl?: string; credit?: string; tags?: string[]; src: string; [key: string]: unknown;
};

const vectorSamples: V012DemoPhoto[] = Array.from({ length: 20 }, (_, index) => ({
  id: `vector-demo-${index + 1}`,
  title: `照片 ${String(index + 1).padStart(2, '0')}`,
  category: '照片',
  src: `${import.meta.env.BASE_URL}demo/photo-${index % 8 + 1}.svg`,
  credit: '内置矢量图库',
  local: true,
}));

export const DEMO_PHOTOS: V012DemoPhoto[] = __LOCAL_DEMO_PHOTOS__ ?? vectorSamples;

// Nearest distinct cover for each of the eight built-in illustrations, computed offline with MobileNetV2.
const nearestVectorCover = [2, 3, 2, 5, 4, 7, 6, 7];
export const DEMO_PHOTO_RECOMMENDATIONS: Partial<Record<string, string[]>> = {
  ...Object.fromEntries(vectorSamples.map((photo, index) => [photo.id, [`vector-demo-${nearestVectorCover[index % 8]}`]])),
  ...__LOCAL_DEMO_RECOMMENDATIONS__,
};

declare global { interface Window { DEMO_PHOTOS?: V012DemoPhoto[]; EngineScene?: unknown; CoreEngineDemo?: unknown; } }
