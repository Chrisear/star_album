const AUTOPLAY_LIMIT = 5;

export function prepareLiveCard(video: HTMLVideoElement, onPlaying: () => void) {
  const finish = () => {
    video.dataset.finished = 'true';
    video.pause();
    video.classList.remove('is-playing');
  };
  video.muted = true;
  video.addEventListener('playing', () => {
    onPlaying();
    video.classList.add('is-playing');
  });
  video.addEventListener('pause', () => video.classList.remove('is-playing'));
  video.addEventListener('waiting', () => video.classList.remove('is-playing'));
  video.addEventListener('ended', finish);
  video.addEventListener('error', finish);
  video.addEventListener('timeupdate', () => {
    if (video.currentTime >= AUTOPLAY_LIMIT) finish();
  });
}

export function syncLiveCard(video: HTMLVideoElement | null, visible: boolean) {
  if (!video) return;
  if (!visible) {
    if (!video.paused) video.pause();
    return;
  }
  if (video.dataset.finished || video.dataset.starting || !video.paused) return;
  if (!video.hasAttribute('src')) video.src = video.dataset.src!;
  video.dataset.starting = 'true';
  void video.play().catch(error => {
    // A pause while play() is pending can be retried when the card is visible again.
    if (error.name !== 'AbortError') video.dataset.finished = 'true';
  }).finally(() => delete video.dataset.starting);
}
