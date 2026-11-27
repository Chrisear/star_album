import { useEffect, useRef } from 'react';
import { uiTokens } from '../../lib/uiTokens';
import { DEMO_PHOTOS } from './demoPhotos';
import { v012Markup } from './v012Markup';
import './v012.css';
import './v012Experience.css';

/** React host for the star album, built on the V0.12 workspace. */
export function V012Workspace() {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    window.DEMO_PHOTOS = DEMO_PHOTOS;
    let active = true;
    let cleanupExperience: (() => void) | undefined;

    void import('./v012Runtime')
      .then(async () => {
        if (!active || !hostRef.current) return;
        const { installV012ExperienceController } = await import('./v012ExperienceController');
        if (!active || !hostRef.current) return;
        cleanupExperience = installV012ExperienceController(hostRef.current);
      })
      .catch((error) => {
        if (active) console.error('Failed to bootstrap the star album', error);
      });

    return () => {
      active = false;
      cleanupExperience?.();
      const demo = window.CoreEngineDemo as { scene?: { dispose?: () => void } } | undefined;
      demo?.scene?.dispose?.();
    };
  }, []);

  return (
    <div
      ref={hostRef}
      className="v012-react-host"
      data-ui-baseline={uiTokens.uiBaseline}
      data-experience-version="1.1"
      dangerouslySetInnerHTML={{ __html: v012Markup }}
    />
  );
}
