const IDLE_RETURN_MS = 10_000;

type CoreEngineWindow = Window & {
  CoreEngineDemo?: {
    getSnapshot?: () => { selectedId?: string | null; paused?: boolean };
    scene?: {
      resize?: () => void;
      reset?: () => void;
      setPaused?: (value: boolean) => void;
    };
  };
};

/** Showcase and selection controls for the album workspace. */
export function installV012ExperienceController(host: HTMLElement) {
  const win = window as CoreEngineWindow;
  const stage = host.querySelector<HTMLElement>('#stage');
  const toolbar = host.querySelector<HTMLElement>('.scene-toolbar');
  if (!stage || !toolbar) return () => undefined;

  let idleTimer = 0;
  let pointerStart: { id: number; x: number; y: number; blank: boolean } | null = null;
  let suppressWake = false;

  const resizeScene = () => {
    requestAnimationFrame(() => win.CoreEngineDemo?.scene?.resize?.());
  };

  const selectedNode = () => host.querySelector<HTMLElement>('.data-node.selected');

  const cancelSelection = () => {
    const node = selectedNode();
    if (!node) return false;
    suppressWake = true;
    node.click();
    queueMicrotask(() => { suppressWake = false; });
    return true;
  };

  const closeDialogs = () => {
    host.querySelectorAll<HTMLDialogElement>('dialog[open]').forEach(dialog => dialog.close());
  };

  const ensureMotionRunning = () => {
    const demo = win.CoreEngineDemo;
    if (demo?.getSnapshot?.().paused) demo.scene?.setPaused?.(false);
  };

  const enterShowcase = (reason: 'manual' | 'idle' | 'escape') => {
    if (host.closest('[hidden]')) return;
    closeDialogs();
    cancelSelection();
    ensureMotionRunning();
    win.CoreEngineDemo?.scene?.reset?.();
    host.classList.add('is-showcase-mode');
    document.body.classList.add('ring-showcase');
    host.dataset.experienceMode = 'showcase';
    host.dataset.showcaseReason = reason;
    resizeScene();
  };

  const exitShowcase = () => {
    if (!host.classList.contains('is-showcase-mode')) return;
    host.classList.remove('is-showcase-mode');
    document.body.classList.remove('ring-showcase');
    host.dataset.experienceMode = 'interactive';
    delete host.dataset.showcaseReason;
    resizeScene();
  };

  const scheduleIdleReturn = () => {
    window.clearTimeout(idleTimer);
    idleTimer = window.setTimeout(() => enterShowcase('idle'), IDLE_RETURN_MS);
  };

  const markInteraction = () => {
    if (!suppressWake) scheduleIdleReturn();
  };

  // Add a manual entry point to the existing scene toolbar.
  const divider = document.createElement('span');
  divider.className = 'toolbar-divider experience-divider';
  const showcaseButton = document.createElement('button');
  showcaseButton.id = 'showcaseButton';
  showcaseButton.type = 'button';
  showcaseButton.className = 'experience-showcase-button';
  showcaseButton.setAttribute('aria-label', '进入全屏动效展示');
  showcaseButton.innerHTML = '<span class="experience-display-icon" aria-hidden="true">◇</span><span>全屏展示</span>';
  toolbar.append(divider, showcaseButton);

  const onShowcaseButtonClick = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    enterShowcase('manual');
    scheduleIdleReturn();
  };

  const onDocumentPointerDown = (event: PointerEvent) => {
    if (!host.contains(event.target as Node)) return;
    markInteraction();
  };

  const onDocumentClick = (event: MouseEvent) => {
    if (!host.contains(event.target as Node) || suppressWake) return;
    if ((event.target as Element).closest('#showcaseButton')) return;
    // Any deliberate click wakes the full interaction UI. If a photo was
    // clicked, the scene has already selected it before this bubbling handler.
    if (host.classList.contains('is-showcase-mode')) exitShowcase();
  };

  const onStagePointerDown = (event: PointerEvent) => {
    if (event.button !== 0 && event.pointerType === 'mouse') return;
    const target = event.target as Element;
    pointerStart = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      blank: !target.closest('[data-entity-id]')
    };
  };

  const onStagePointerUp = (event: PointerEvent) => {
    const start = pointerStart;
    pointerStart = null;
    if (!start || start.id !== event.pointerId || !start.blank) return;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 8) return;
    if (host.classList.contains('is-showcase-mode')) return;
    // A short click on the scene background cancels the current photo.
    cancelSelection();
  };

  const onStagePointerCancel = () => { pointerStart = null; };

  const onKeyDown = (event: KeyboardEvent) => {
    if (host.closest('[hidden]')) return;
    if (event.key !== 'Escape') {
      if (host.contains(document.activeElement)) markInteraction();
      return;
    }
    event.preventDefault();
    event.stopImmediatePropagation();
    enterShowcase('escape');
    scheduleIdleReturn();
  };

  showcaseButton.addEventListener('click', onShowcaseButtonClick);
  document.addEventListener('pointerdown', onDocumentPointerDown, true);
  document.addEventListener('click', onDocumentClick);
  document.addEventListener('keydown', onKeyDown, true);
  stage.addEventListener('pointerdown', onStagePointerDown);
  stage.addEventListener('pointerup', onStagePointerUp);
  stage.addEventListener('pointercancel', onStagePointerCancel);

  host.dataset.experienceMode = 'interactive';
  scheduleIdleReturn();

  return () => {
    window.clearTimeout(idleTimer);
    showcaseButton.removeEventListener('click', onShowcaseButtonClick);
    document.removeEventListener('pointerdown', onDocumentPointerDown, true);
    document.removeEventListener('click', onDocumentClick);
    document.removeEventListener('keydown', onKeyDown, true);
    stage.removeEventListener('pointerdown', onStagePointerDown);
    stage.removeEventListener('pointerup', onStagePointerUp);
    stage.removeEventListener('pointercancel', onStagePointerCancel);
    divider.remove();
    showcaseButton.remove();
    host.classList.remove('is-showcase-mode');
    document.body.classList.remove('ring-showcase');
  };
}
