type Point = [number, number, number];
type Projected = { x: number; y: number; z: number; k: number };
type TorusPoint = (u: number, v: number, radius?: number) => Point;
type Project = (point: Point) => Projected;

const TAU = Math.PI * 2;
const PALETTE = ['#8bb6ff', '#c3d8f9', '#e7edf5', '#fff0d3', '#f4c68d'];
const MAJOR_STEPS = 96;
const TUBE_STEPS = 32;

export class StarRing {
  private readonly surface: Point[] = [];
  private readonly stars: { point: Point; color: number; size: number; light: number }[] = [];
  private readonly halos = PALETTE.map(color => {
    const sprite = document.createElement('canvas');
    sprite.width = sprite.height = 32;
    const ctx = sprite.getContext('2d');
    if (!ctx) return sprite;
    const gradient = ctx.createRadialGradient(16, 16, 0, 16, 16, 16);
    gradient.addColorStop(0, color);
    gradient.addColorStop(.18, color + '66');
    gradient.addColorStop(.48, color + '18');
    gradient.addColorStop(1, color + '00');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 32, 32);
    return sprite;
  });
  private depthWidth = 0;
  private depthHeight = 0;
  private depth = new Float32Array(0);
  private viewKey = '';
  private readonly depthScale: number;

  constructor(point: TorusPoint, private readonly touch: boolean) {
    this.depthScale = touch ? 4 : 2;
    for (let u = 0; u <= MAJOR_STEPS; u++) {
      for (let v = 0; v <= TUBE_STEPS; v++) {
        this.surface.push(point(u / MAJOR_STEPS * TAU, v / TUBE_STEPS * TAU));
      }
    }

    let seed = 0x51a7ac;
    const random = () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return seed / 4294967296;
    };
    while (this.stars.length < 12800) {
      const u = random() * TAU;
      const v = random() * TAU;
      const radius = Math.sqrt(.06 + .94 * random());
      // Soft spiral bands give the star cloud structure without a visible grid.
      const wave = .5 + .5 * Math.cos(3 * u - 2.6 * radius * Math.cos(v) + Math.sin(v));
      if (random() > .26 + .5 * wave + .20 * radius) continue;
      const color = Math.round(random() * (PALETTE.length - 1));
      this.stars.push({
        point: point(u, v, radius),
        color,
        size: .45 + random() ** 3 * 1.45,
        light: .40 + random() * .60,
      });
    }
  }

  draw(ctx: CanvasRenderingContext2D, project: Project, viewProject: Project, viewKey: string,
       width: number, height: number, compact: boolean) {
    if (viewKey !== this.viewKey) {
      this.rebuildDepth(viewProject, width, height);
      this.viewKey = viewKey;
    }
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    const stride = this.touch ? 3 : compact ? 2 : 1;
    const haloThreshold = this.touch ? 1.45 : 1.2;
    for (let i = 0; i < this.stars.length; i += stride) {
      const star = this.stars[i];
      const p = project(star.point);
      const x = Math.floor(p.x / this.depthScale);
      const y = Math.floor(p.y / this.depthScale);
      if (x < 0 || y < 0 || x >= this.depthWidth || y >= this.depthHeight) continue;
      const front = this.depth[y * this.depthWidth + x];
      if (!Number.isFinite(front)) continue;
      const visibility = Math.exp(-Math.max(0, front - p.z) / .85);
      const size = star.size * p.k;
      if (star.size > haloThreshold) {
        const haloSize = size * 6;
        ctx.globalAlpha = star.light * visibility * .70;
        ctx.drawImage(this.halos[star.color], p.x - haloSize / 2, p.y - haloSize / 2, haloSize, haloSize);
      }
      ctx.globalAlpha = star.light * visibility;
      ctx.fillStyle = PALETTE[star.color];
      ctx.fillRect(p.x - size / 2, p.y - size / 2, size, size);
    }
    ctx.restore();
  }

  private rebuildDepth(project: Project, width: number, height: number) {
    // The torus is rotationally symmetric. Only camera and viewport changes
    // invalidate the depth buffer while the stars continue to orbit.
    const w = this.depthWidth = Math.ceil(width / this.depthScale);
    const h = this.depthHeight = Math.ceil(height / this.depthScale);
    this.depth = new Float32Array(w * h).fill(-Infinity);
    const vertices = this.surface.map(point => {
      const p = project(point);
      return { x: p.x / this.depthScale, y: p.y / this.depthScale, z: p.z };
    });
    const triangle = (a: typeof vertices[number], b: typeof a, c: typeof a) => {
      const denominator = (b.y - c.y) * (a.x - c.x) + (c.x - b.x) * (a.y - c.y);
      if (Math.abs(denominator) < .0001) return;
      const xMin = Math.max(0, Math.floor(Math.min(a.x, b.x, c.x)));
      const xMax = Math.min(w - 1, Math.ceil(Math.max(a.x, b.x, c.x)));
      const yMin = Math.max(0, Math.floor(Math.min(a.y, b.y, c.y)));
      const yMax = Math.min(h - 1, Math.ceil(Math.max(a.y, b.y, c.y)));
      for (let y = yMin; y <= yMax; y++) {
        for (let x = xMin; x <= xMax; x++) {
          const wa = ((b.y - c.y) * (x + .5 - c.x) + (c.x - b.x) * (y + .5 - c.y)) / denominator;
          const wb = ((c.y - a.y) * (x + .5 - c.x) + (a.x - c.x) * (y + .5 - c.y)) / denominator;
          const wc = 1 - wa - wb;
          if (wa < 0 || wb < 0 || wc < 0) continue;
          const z = wa * a.z + wb * b.z + wc * c.z;
          const index = y * w + x;
          if (z > this.depth[index]) this.depth[index] = z;
        }
      }
    };
    const row = TUBE_STEPS + 1;
    for (let u = 0; u < MAJOR_STEPS; u++) {
      for (let v = 0; v < TUBE_STEPS; v++) {
        const i = u * row + v;
        triangle(vertices[i], vertices[i + row], vertices[i + row + 1]);
        triangle(vertices[i], vertices[i + row + 1], vertices[i + 1]);
      }
    }
  }
}
