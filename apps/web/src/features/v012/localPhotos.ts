type LocalPhoto = {
  id: string;
  title: string;
  src: string;
  motionSrc?: string;
  category: string;
  local: true;
};

const MIB = 1024 * 1024;
const HEIC = /\.(heic|heif)$/i;
const MOTION = /\.(mov|mp4)$/i;
const basename = (file: File) => file.name.replace(/\.[^.]+$/, '');
const fileKey = (file: File) => basename(file).normalize('NFC').toLowerCase();

async function coverUrl(file: File) {
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
    return url;
  } catch {
    URL.revokeObjectURL(url);
    if (!HEIC.test(file.name) && !/^image\/(heic|heif)/i.test(file.type)) return;
    try {
      const { heicTo } = await import('heic-to');
      const cover = await heicTo({ blob: file, type: 'image/jpeg', quality: .9 });
      return URL.createObjectURL(cover);
    } catch {
      return;
    }
  }
}

export async function loadLocalPhotos(files: File[], batch: number) {
  const stills = files.filter(file => !MOTION.test(file.name) &&
    (file.type.startsWith('image/') || /\.(jpe?g|png|gif|webp|avif|heic|heif)$/i.test(file.name)));
  const clips = files.filter(file => MOTION.test(file.name));
  const photos: LocalPhoto[] = [];
  let stillBytes = 0;
  let clipBytes = 0;
  let paired = 0;
  for (const file of stills) {
    if (photos.length >= 12) break;
    if (!file.size || file.size > 10 * MIB || stillBytes + file.size > 32 * MIB) continue;
    const src = await coverUrl(file);
    if (!src) continue;
    stillBytes += file.size;
    const key = fileKey(file);
    const matches = clips.filter(clip => fileKey(clip) === key);
    const clip = matches.length === 1 && stills.filter(still => fileKey(still) === key).length === 1
      ? matches[0] : undefined;
    let motionSrc: string | undefined;
    if (clip?.size && clip.size <= 32 * MIB && clipBytes + clip.size <= 128 * MIB) {
      const type = /\.mp4$/i.test(clip.name) ? 'video/mp4' : 'video/quicktime';
      motionSrc = URL.createObjectURL(clip.slice(0, clip.size, type));
      clipBytes += clip.size;
      paired++;
    }
    photos.push({
      id: `local_${batch}_${photos.length}`,
      title: basename(file),
      src,
      motionSrc,
      category: motionSrc ? '实况照片' : '本地照片',
      local: true,
    });
  }
  return { photos, paired, skippedStills: stills.length - photos.length, skippedClips: clips.length - paired };
}

export function releaseLocalPhotos(photos: LocalPhoto[]) {
  for (const photo of photos) {
    URL.revokeObjectURL(photo.src);
    if (photo.motionSrc) URL.revokeObjectURL(photo.motionSrc);
  }
}
