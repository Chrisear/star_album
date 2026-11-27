import type { AlbumGroups, AlbumPhoto, AlbumPhotoPage, AlbumView, GrowthEventInput, GrowthEvents, RelatedEntity, SceneEntity, SceneFeed, TimelineBucket, ClusterSummary, SlideshowConfig, SlideshowState } from '@core-engine/contracts';

const json = async <T>(url: string, signal?: AbortSignal, method?: 'POST' | 'PUT' | 'DELETE', body?: GrowthEventInput | SlideshowConfig): Promise<T> => {
  const headers = new Headers({ Accept: 'application/json' });
  if (body) headers.set('Content-Type', 'application/json');
  const response = await fetch(url, { headers, signal, method, body: body ? JSON.stringify(body) : undefined });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json() as Promise<T>;
};

export const api = {
  scene: () => json<SceneFeed>('/api/v1/scene'),
  photos: () => json<SceneEntity[]>('/api/v1/photos'),
  related: (id: string) => json<RelatedEntity[]>(`/api/v1/photos/${encodeURIComponent(id)}/related`),
  timeline: () => json<TimelineBucket[]>('/api/v1/timeline'),
  clusters: () => json<ClusterSummary[]>('/api/v1/clusters'),
  albumGroups: (view: AlbumView, signal: AbortSignal) =>
    json<AlbumGroups>(`/api/v1/archive/groups?${new URLSearchParams({ view })}`, signal),
  albumPhotos: (view: AlbumView, group: string, offset: number, signal: AbortSignal) =>
    json<AlbumPhotoPage>(`/api/v1/archive/photos?${new URLSearchParams({ view, group, offset: String(offset) })}`, signal),
  ringSample: () => json<AlbumPhoto[]>('/api/v1/archive/ring-sample'),
  recommendedAlbumPhoto: (id: string, signal: AbortSignal) =>
    json<AlbumPhoto | null>(`/api/v1/archive/photos/${encodeURIComponent(id)}/next?relation=themes`, signal),
  similarAlbumPhotos: (id: string, limit: number, signal: AbortSignal) =>
    json<{ items: (AlbumPhoto & { score?: number })[]; basis: string }>(
      `/api/v1/archive/photos/${encodeURIComponent(id)}/similar?limit=${limit}`, signal),
  growthEvents: (signal?: AbortSignal) => json<GrowthEvents>('/api/v1/archive/growth/events', signal),
  saveGrowthEvent: (id: string | undefined, input: GrowthEventInput) =>
    json<{ id: string; revision: number }>(
      id ? `/api/v1/archive/growth/events/${encodeURIComponent(id)}` : '/api/v1/archive/growth/events',
      undefined, id ? 'PUT' : 'POST', input),
  deleteGrowthEvent: (id: string, revision: number) =>
    json<{ id: string; revision: number }>(`/api/v1/archive/growth/events/${encodeURIComponent(id)}?revision=${revision}`, undefined, 'DELETE'),
  slideshow: (signal?: AbortSignal) => json<SlideshowState>('/api/v1/archive/slideshow', signal),
  slideshowCatalog: (signal?: AbortSignal) => json<{ photos: AlbumPhoto[] }>('/api/v1/archive/slideshow/catalog', signal),
  saveSlideshow: (config: SlideshowConfig) =>
    json<{ revision: number }>('/api/v1/archive/slideshow', undefined, 'PUT', config),
};
