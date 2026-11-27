export type DataKind = 'photo' | 'database' | 'device' | 'task' | (string & {});

export interface SceneEntity {
  id: string;
  kind: DataKind;
  title: string;
  thumbnailUrl?: string;
  previewUrl?: string;
  takenAt?: string;
  metadata?: Record<string, unknown>;
}

export interface RelatedEntity {
  entity: SceneEntity;
  score: number;
  relationType: 'visual' | 'time' | 'manual' | 'cluster' | (string & {});
}

export interface TimelineBucket {
  key: string;
  label: string;
  count: number;
  cover?: SceneEntity;
}

export interface ClusterSummary {
  id: string;
  label: string;
  size: number;
  cover?: SceneEntity;
}

export interface SceneFeed {
  entities: SceneEntity[];
  generatedAt: string;
  source: 'demo' | 'nas' | 'cache';
}

export type AlbumView = 'timeline' | 'places' | 'themes';

export interface AlbumGroup {
  id: string;
  label: string;
  count: number;
  coverUrl: string;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: 'exif' | 'demo' | null;
}

export interface AlbumGroups {
  available: boolean;
  groups: AlbumGroup[];
  model?: string;
  generatedAt?: string;
  demo?: boolean;
  sampleNotice?: string | null;
}

export interface AlbumPhoto {
  id: string;
  title: string;
  takenAt: string | null;
  thumbnailUrl: string;
  previewUrl: string;
  /** Reserved for libraries that expose video/live media. Absent for photo-only indexes. */
  mediaType?: 'image' | 'video';
  videoUrl?: string;
  /** Video duration in seconds; stills use the slideshow interval instead. */
  duration?: number;
}

export interface AlbumPhotoPage {
  photos: AlbumPhoto[];
  nextOffset: number | null;
}

export interface GrowthPhoto extends Omit<AlbumPhoto, 'thumbnailUrl' | 'previewUrl'> {
  available: boolean;
  thumbnailUrl?: string;
  previewUrl?: string;
}

export type GrowthPosterTheme =
  | 'birth' | 'full-month' | 'feeding' | 'rolling' | 'sitting' | 'crawling' | 'standing' | 'walking'
  | 'toys' | 'first-tooth' | 'first-words' | 'bath' | 'sleep' | 'birthday' | 'crafts' | 'outdoors';

export interface GrowthEvent {
  id: string;
  title: string;
  date: string;
  description: string;
  origin: 'draft' | 'saved';
  revision: number;
  photos: GrowthPhoto[];
  coverPhotoId?: string;
  posterTheme?: GrowthPosterTheme;
}

export interface GrowthEventInput {
  title: string;
  date: string;
  description: string;
  photoIds: string[];
  coverPhotoId?: string | null;
  posterTheme?: GrowthPosterTheme | null;
  revision: number;
}

export interface GrowthEvents {
  ready: boolean;
  demo: boolean;
  events: GrowthEvent[];
}

/** A manually curated, ordered list of photos for looping display. */
export interface SlideshowItem {
  id: string;
  title: string;
  thumbnailUrl: string;
  previewUrl: string;
  /** Media is a still image by default; video support is a reserved capability. */
  mediaType?: 'image' | 'video';
  videoUrl?: string;
  /** Seconds for a still; video items play to their own duration. */
  duration?: number;
}

export interface SlideshowConfig {
  /** Items reference stable photo IDs from the current library. */
  photoIds: string[];
  intervalSeconds: number;
  kenBurns: boolean;
  musicEnabled: boolean;
  musicUrl: string | null;
  introTitle: string;
  introSubtitle: string;
  outroTitle: string;
  outroSubtitle: string;
  showIntro: boolean;
  showOutro: boolean;
  muted: boolean;
  revision: number;
}

export interface SlideshowState {
  config: SlideshowConfig;
  /** Resolved items in the exact order configured; unavailable IDs are dropped. */
  items: SlideshowItem[];
  availableMusic: { name: string; url: string }[];
  libraryAvailable: boolean;
}

export const DEFAULT_SLIDESHOW: SlideshowConfig = {
  photoIds: [],
  intervalSeconds: 6,
  kenBurns: true,
  musicEnabled: false,
  musicUrl: null,
  introTitle: '周岁快乐',
  introSubtitle: '',
  outroTitle: '周岁快乐',
  outroSubtitle: '',
  showIntro: true,
  showOutro: true,
  muted: true,
  revision: 0,
};
