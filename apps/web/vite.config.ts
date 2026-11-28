import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig, normalizePath } from 'vite';
import react from '@vitejs/plugin-react';

function localLiveSamples() {
  const directory = resolve(import.meta.dirname, '../../validation/live-photo-samples');
  if (!existsSync(directory)) return [];
  const files = readdirSync(directory, { withFileTypes: true }).filter(file => file.isFile()).map(file => file.name);
  const asset = (name: string) => '/@fs/' + encodeURI(normalizePath(resolve(directory, name)));
  return files.filter(name => /\.(mov|mp4)$/i.test(name)).flatMap(name => {
    const title = name.replace(/\.[^.]+$/, '');
    const cover = files.find(file => file.toLowerCase() === `${title.toLowerCase()}.jpg`);
    const preview = `preview/${title}.jpg`;
    const still = cover ?? (existsSync(resolve(directory, preview)) ? preview : undefined);
    return still ? [{
      id: `live_sample_${title}`,
      title,
      src: asset(still),
      motionSrc: asset(name),
      category: '实况样本',
      credit: '本机实况测试样本',
      local: true,
    }] : [];
  });
}

const localDemoCatalog = resolve(import.meta.dirname, '../../validation/demo-photos.local.json');
const localDemoRecommendations = resolve(import.meta.dirname, '../../validation/demo-recommendations.local.json');

export default defineConfig(({ command, isPreview }) => {
  const useLocalFixtures = command === 'serve' && !isPreview && process.env.STAR_ALBUM_DEV_FIXTURES === '1';
  return {
    plugins: [react()],
    css: { transformer: 'lightningcss', lightningcss: { targets: { safari: 14 << 16 } } },
    build: { target: 'safari14', cssTarget: 'safari14' },
    define: {
      __LOCAL_LIVE_SAMPLES__: JSON.stringify(useLocalFixtures ? localLiveSamples() : []),
      __LOCAL_DEMO_PHOTOS__: useLocalFixtures && existsSync(localDemoCatalog)
        ? readFileSync(localDemoCatalog, 'utf8')
        : 'null',
      __LOCAL_DEMO_RECOMMENDATIONS__: useLocalFixtures && existsSync(localDemoRecommendations)
        ? readFileSync(localDemoRecommendations, 'utf8')
        : '{}',
    },
    server: {
      port: 5173,
      proxy: {
        '/api': process.env.CORE_ENGINE_API_TARGET || 'http://127.0.0.1:8000'
      }
    }
  };
});
