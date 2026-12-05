// @ts-nocheck
import { showDialog } from '../../lib/dialog';
import { api } from '../../lib/api';
import { DEMO_PHOTO_RECOMMENDATIONS } from './demoPhotos';
import { StarRing } from './starRing';
import { loadLocalPhotos, releaseLocalPhotos } from './localPhotos';
import { prepareLiveCard, syncLiveCard } from './liveCard';
/* Dependency-free perspective scene. Business data stays outside this renderer. */
(() => {
  'use strict';
  const TAU = Math.PI * 2;
  const ORBIT_PERIOD = 110;
  const RING_FIT_RATIO = .704;
  const PHOTO_GAP = 12;
  const PHOTO_FADE_IN = .24;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const ease = x => x * x * (3 - 2 * x);
  const hash = n => { const v = Math.sin(n * 127.1 + 311.7) * 43758.5453; return v - Math.floor(v); };

  class EngineScene {
    constructor({stage, canvas, nodeLayer, renderNode, onSelect, onChange}) {
      Object.assign(this, {stage, canvas, nodeLayer, renderNode, onSelect, onChange});
      this.ctx = canvas.getContext('2d', {alpha:true});
      this.entities = []; this.relations = []; this.nodes = new Map(); this.positions = new Map();
      this.activePhotos = new Map(); this.photoBag = []; this.photoClock = 0; this.nextPhotoAt = 0;
      this.photoSerial = 0; this.photoEvents = []; this.lastPhotoId = null;
      this.density={photos:2,purple:1};
      this.outerRotationSpeed=.5;
      this.signalSpeed=3;this.signalTime=0;this.attachmentLinks=new Map();this.attachmentSerial=0;this.attachmentEvents=[];
      this.outerEnvelope=null;this.bodyEnvelope=null;this.envelopeKey=null;
      this.selectedId = null; this.paused = false;
      this.touch = matchMedia('(pointer: coarse)').matches;
      this.needsDraw = true;
      this.reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
      this.motionTime = 0; this.orbitTime = 0; this.offset = 0;
      this.tilt = -.94; this.roll = .42; this.zoom = 1;
      this.torus = {majorRadius:2.72,tubeRadius:1.08};
      this.networkNodes=[];this.dataLinks=[];this.linkSerial=0;this.nextLinkAt=0;this.flowHeads=[];
      this.frames = 0; this.fps = 30; this.lastFrame = 0; this.pointers = new Map();
      this.stars = [];
      this.makeGeometry(); this.bind(); this.resize();
      if (this.ctx) this.frameId = requestAnimationFrame(t => this.tick(t));
      else document.getElementById('sceneFallback').hidden = false;
    }

    makeGeometry() {
      const point=(u,v,rho=1)=>this.torusPoint(u,v,rho);
      this.starRing = new StarRing(point, this.touch);
      this.fitPoints=[];
      for(let u=0;u<48;u++)for(let v=0;v<24;v++)this.fitPoints.push(point(u/48*TAU,v/24*TAU,1.12));
      for(let i=0;i<108;i++){
        const u=i/108*TAU+.035*(hash(i+93)-.5),v=hash(i+881)*TAU;
        this.networkNodes.push({p:point(u,v,.22+hash(i+351)*.64)});
      }
      this.networkNeighbors=this.networkNodes.map((node,i)=>this.networkNodes.map((other,j)=>({index:j,distance:Math.hypot(...node.p.map((v,k)=>v-other.p[k]))})).filter(v=>v.index!==i&&v.distance>.12&&v.distance<=.88));
      for(let i=0;i<10;i++)this.spawnDataLink(Math.random()*.80);
      this.nextLinkAt=.12;
      this.flowLanes=Array.from({length:3},(_,i)=>({v:-.94+i*.94,period:10+i*1.2,offset:hash(i+72)*TAU,count:2,trail:.24+hash(i+16)*.17}));
      this.glows={blue:this.makeGlow([100,207,255]),purple:this.makeGlow([183,116,255])};
      for(let i=0;i<66;i++) this.stars.push({x:hash(i+1),y:hash(i+101),r:.4+hash(i+23)*.9,phase:hash(i+19)*TAU});
    }

    torusPoint(u,v,rho=1){const r=this.torus.majorRadius+this.torus.tubeRadius*rho*Math.cos(v);return [r*Math.cos(u),r*Math.sin(u),this.torus.tubeRadius*rho*Math.sin(v)];}
    makeGlow(rgb){
      const c=document.createElement('canvas');c.width=c.height=64;const ctx=c.getContext('2d');if(!ctx)return c;
      const g=ctx.createRadialGradient(32,32,0,32,32,32),color=rgb.join(',');
      g.addColorStop(0,`rgba(244,249,255,1)`);g.addColorStop(.10,`rgba(${color},.92)`);g.addColorStop(.28,`rgba(${color},.35)`);g.addColorStop(1,`rgba(${color},0)`);
      ctx.fillStyle=g;ctx.fillRect(0,0,64,64);return c;
    }
    makeProjector(phase){
      const cp=Math.cos(phase),sp=Math.sin(phase),ct=Math.cos(this.tilt),st=Math.sin(this.tilt),cr=Math.cos(this.roll),sr=Math.sin(this.roll),s=this.baseScale*this.zoom,cx=this.cx,cy=this.cy;
      return p=>{const x=p[0]*cp-p[1]*sp,y=p[0]*sp+p[1]*cp,yy=y*ct-p[2]*st,z=y*st+p[2]*ct,k=11.5/(11.5-z);return {x:cx+(x*cr-yy*sr)*s*k,y:cy-(x*sr+yy*cr)*s*k,z,k};};
    }
    fitView(force=false){
      const key=[this.w,this.h,this.tilt,this.roll].join('|');if(!force&&this.fitKey===key)return;this.fitKey=key;
      let minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity;
      for(const p of this.fitPoints){const v=this.transform(p),k=11.5/(11.5-v[2]),x=v[0]*k,y=-v[1]*k;minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,y);maxY=Math.max(maxY,y);}
      const top=this.compact?53:60,bottom=this.compact?20:25,side=this.compact?12:22;
      const width=maxX-minX,height=maxY-minY,peak=this.photoSizeBase(true)*1.06;
      const normalScale=Math.min((this.w-side*2)/width,(this.h-top-bottom)/height);
      const horizontalRoom=(this.w-side*2-2*(peak+20))/width,verticalRoom=(this.h-top-bottom-2*(peak*.75+20))/height;
      this.baseScale=RING_FIT_RATIO*Math.min(normalScale,Math.max(horizontalRoom,verticalRoom,normalScale*.48));
      this.cx=this.w*.5-(minX+maxX)*this.baseScale*.5;
      this.cy=top+(this.h-top-bottom)*.5-(minY+maxY)*this.baseScale*.5;
    }
    convexEnvelope(points){
      const sorted=points.map(p=>({x:p.x,y:p.y})).sort((a,b)=>a.x-b.x||a.y-b.y),cross=(o,a,b)=>(a.x-o.x)*(b.y-o.y)-(a.y-o.y)*(b.x-o.x);
      const lower=[],upper=[];
      for(const p of sorted){while(lower.length>=2&&cross(lower[lower.length-2],lower[lower.length-1],p)<=0)lower.pop();lower.push(p);}
      for(let i=sorted.length-1;i>=0;i--){const p=sorted[i];while(upper.length>=2&&cross(upper[upper.length-2],upper[upper.length-1],p)<=0)upper.pop();upper.push(p);}
      lower.pop();upper.pop();const vertices=lower.concat(upper),axes=[];
      const addAxis=(nx,ny)=>{const length=Math.hypot(nx,ny);nx/=length;ny/=length;const projections=vertices.map(p=>p.x*nx+p.y*ny);axes.push({x:nx,y:ny,min:Math.min(...projections),max:Math.max(...projections)});};
      for(let i=0;i<vertices.length;i++){const a=vertices[i],b=vertices[(i+1)%vertices.length];addAxis(b.y-a.y,a.x-b.x);}
      addAxis(1,0);addAxis(0,1);return {vertices,axes};
    }
    updateEnvelopes(){
      const key=[this.fitKey,this.zoom,this.baseScale].join('|');if(key===this.envelopeKey)return;this.envelopeKey=key;
      const project=this.makeProjector(0);this.outerEnvelope=this.convexEnvelope(this.fitPoints.map(project));
      const body=[];for(let u=0;u<48;u++)for(let v=0;v<20;v++)body.push(project(this.torusPoint(u/48*TAU,v/20*TAU)));
      this.bodyEnvelope=this.convexEnvelope(body);
    }
    isOutsideRing(p,width,height,gap=6){
      return this.outerEnvelope.axes.some(a=>{const center=p.x*a.x+p.y*a.y,support=Math.abs(a.x)*width/2+Math.abs(a.y)*height/2;return center-support>a.max+gap||center+support<a.min-gap;});
    }
    exteriorPlacement(angle,width,height,extra=8){
      if(!this.outerEnvelope)return null;const dx=Math.cos(angle),dy=Math.sin(angle),pad=8,top=48,bottom=this.h-35;
      const minX=width/2+pad,maxX=this.w-width/2-pad,minY=top+height/2,maxY=bottom-height/2;
      if(minX>maxX||minY>maxY)return null;
      let distance=Infinity;
      for(const a of this.outerEnvelope.axes){
        const along=dx*a.x+dy*a.y,origin=this.cx*a.x+this.cy*a.y,support=Math.abs(a.x)*width/2+Math.abs(a.y)*height/2;
        if(along>1e-6)distance=Math.min(distance,(a.max-origin+support+9)/along);
        else if(along< -1e-6)distance=Math.min(distance,(a.min-origin-support-9)/along);
      }
      const p={x:this.cx+dx*(distance+extra),y:this.cy+dy*(distance+extra),z:0,k:1};
      if(p.x<minX||p.x>maxX||p.y<minY||p.y>maxY||!this.isOutsideRing(p,width,height,6))return null;
      return p;
    }
    nearestRingPoint(point){
      let best=null,bestDistance=Infinity;const vertices=this.bodyEnvelope.vertices;
      for(let i=0;i<vertices.length;i++){
        const a=vertices[i],b=vertices[(i+1)%vertices.length],dx=b.x-a.x,dy=b.y-a.y,t=clamp(((point.x-a.x)*dx+(point.y-a.y)*dy)/(dx*dx+dy*dy),0,1);
        const candidate={x:a.x+dx*t,y:a.y+dy*t},distance=Math.hypot(candidate.x-point.x,candidate.y-point.y);
        if(distance<bestDistance){bestDistance=distance;best=candidate;}
      }
      return best;
    }
    isTransient(entity){return entity.presentation?.mode!=='static';}
    get dataLinkLimit(){return this.compact?10:16;}
    get rotationPhase(){return this.orbitTime*TAU/ORBIT_PERIOD+this.offset;}
    spawnDataLink(initialProgress=0){
      const count=this.networkNodes.length;if(!count)return;
      const a=Math.floor(Math.random()*count),neighbors=this.networkNeighbors[a];if(!neighbors.length)return;
      const choice=neighbors[Math.floor(Math.random()*neighbors.length)],b=choice.index;
      if(this.dataLinks.some(l=>(l.a===a&&l.b===b)||(l.a===b&&l.b===a)))return;
      const duration=2.2+Math.random()*2.0;
      this.dataLinks.push({id:++this.linkSerial,a,b,length:choice.distance,start:this.signalTime-duration*initialProgress,duration,strength:.55+Math.random()*.45});
    }
    advanceDataLinks(){
      this.dataLinks=this.dataLinks.filter(link=>this.signalTime-link.start<link.duration);
      if(this.signalTime>=this.nextLinkAt){
        if(this.dataLinks.length<this.dataLinkLimit)this.spawnDataLink();
        this.nextLinkAt=this.signalTime+.20+Math.random()*.12;
      }
    }

    bind() {
      this.resizeObserver = new ResizeObserver(() => this.resize()); this.resizeObserver.observe(this.stage);
      document.addEventListener('visibilitychange',()=>{
        this.lastFrame=performance.now();
        if(document.hidden)this.nodeLayer.querySelectorAll('.live-motion').forEach(video=>syncLiveCard(video,false));
      });
      const media=matchMedia('(prefers-reduced-motion: reduce)');
      media.addEventListener('change',ev=>{this.reduced=ev.matches; this.needsDraw=true; this.onChange?.();});
      this.stage.addEventListener('pointerdown',ev=>{
        if(ev.button!==0&&ev.pointerType==='mouse') return;
        this.pointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
        if(this.pointers.size===1) {
          this.press={id:ev.target.closest('[data-entity-id]')?.dataset.entityId || null,x:ev.clientX,y:ev.clientY,tilt:this.tilt,roll:this.roll,offset:this.offset,moved:false,multi:false};
          this.stage.setPointerCapture(ev.pointerId); this.stage.classList.add('dragging');
        } else if(this.press) {
          this.press.multi=true; const pp=[...this.pointers.values()];
          this.pinch={distance:Math.hypot(pp[0].x-pp[1].x,pp[0].y-pp[1].y),zoom:this.zoom};
        }
      });
      this.stage.addEventListener('pointermove',ev=>{
        if(!this.pointers.has(ev.pointerId)) return;
        this.pointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
        if(this.pointers.size>=2 && this.pinch) {
          const pp=[...this.pointers.values()];
          this.zoom=clamp(this.pinch.zoom*Math.hypot(pp[0].x-pp[1].x,pp[0].y-pp[1].y)/this.pinch.distance,.72,1.22); this.needsDraw=true; return;
        }
        if(!this.press || this.press.multi) return;
        const dx=ev.clientX-this.press.x,dy=ev.clientY-this.press.y;
        if(Math.hypot(dx,dy)>8) this.press.moved=true;
        if(this.press.moved){this.offset=this.press.offset+dx*.005;this.tilt=clamp(this.press.tilt+dy*.003,-1.20,-.55);this.roll=clamp(this.press.roll+dx*.0006,-.4,.55);this.needsDraw=true;}
      });
      const release=ev=>{
        const p=this.press;
        if(ev.type==='pointerup'&&p&&!p.moved&&!p.multi&&p.id) this.onSelect?.(p.id);
        this.pointers.delete(ev.pointerId);
        if(!this.pointers.size){this.press=null;this.pinch=null;this.stage.classList.remove('dragging');}
      };
      this.stage.addEventListener('pointerup',release); this.stage.addEventListener('pointercancel',release);
      this.stage.addEventListener('wheel',ev=>{ev.preventDefault();this.zoom=clamp(this.zoom-ev.deltaY*.00045,.72,1.22);this.needsDraw=true;},{passive:false});
      this.stage.addEventListener('keydown',ev=>{
        if(ev.target!==this.stage) return;
        if(ev.key==='ArrowLeft')this.offset-=.16;
        else if(ev.key==='ArrowRight')this.offset+=.16;
        else if(ev.key==='ArrowUp')this.tilt=clamp(this.tilt+.06,-1.20,-.55);
        else if(ev.key==='ArrowDown')this.tilt=clamp(this.tilt-.06,-1.20,-.55);
        else return;this.needsDraw=true;ev.preventDefault();
      });
    }

    resize() {
      this.needsDraw=true;
      const rect=this.stage.getBoundingClientRect();this.w=rect.width;this.h=rect.height;
      if(!this.w||!this.h){
        this.nodeLayer.querySelectorAll('.live-motion').forEach(video=>syncLiveCard(video,false));
        return;
      }
      this.dpr=Math.min(devicePixelRatio||1,this.touch?1.2:1.65);this.canvas.width=Math.max(1,Math.round(this.w*this.dpr));this.canvas.height=Math.max(1,Math.round(this.h*this.dpr));
      this.compact=this.w<480;this.fitView(true);this.updateEnvelopes();
      this.photoBaseWidth=matchMedia('(max-width:480px)').matches?78:88;
      for(const photo of this.activePhotos.values()){
        photo.peakWidth=this.photoSizeBase()*photo.sizeFactor;photo.endWidth=photo.peakWidth*.13;
      }
      if(this.ctx)this.ctx.setTransform(this.dpr,0,0,this.dpr,0,0);
    }

    setEntities(entities,relations,preservePhotos=false) {
      this.needsDraw=true;
      const previousPool=this.entities.filter(e=>this.isTransient(e)).map(e=>e.id).join('|');
      this.entities=entities;this.relations=relations;
      const ids=new Set(entities.map(e=>e.id));
      for(const id of this.nodes.keys())if(!ids.has(id))this.removePhoto(id);
      const nextPool=entities.filter(e=>this.isTransient(e)).map(e=>e.id).join('|');
      if(!preservePhotos&&previousPool!==nextPool){this.photoBag=[];this.clearPhotos();this.seedPhotos();}
      for(const entity of entities)if(!this.isTransient(entity))this.ensureNode(entity);
      this.refreshSelection();
    }

    ensureNode(entity){
      if(this.nodes.has(entity.id))return this.nodes.get(entity.id);
      const node=document.createElement('button');node.className='data-node '+(entity.type==='photo'?'photo-node':'generic-node');
      node.dataset.entityId=entity.id;node.title=entity.title;node.setAttribute('aria-label',`查看${entity.type==='photo'?'照片':'数据'}：${entity.title}`);
      node.innerHTML=this.renderNode(entity);node.addEventListener('click',ev=>{if(ev.detail===0)this.onSelect?.(entity.id);});
      const video=node.querySelector('.live-motion');
      if(video)prepareLiveCard(video,()=>{
        const photo=this.activePhotos.get(entity.id);
        if(photo)photo.age=PHOTO_FADE_IN;
      });
      node.addEventListener('dragstart',ev=>ev.preventDefault());this.nodeLayer.appendChild(node);this.nodes.set(entity.id,node);
      return node;
    }

    // The photo catalogue is permanent; only short-lived display instances enter the scene.
    removePhoto(id){
      this.removeAttachment(id);
      syncLiveCard(this.nodes.get(id)?.querySelector('.live-motion'),false);
      this.nodes.get(id)?.remove();this.nodes.delete(id);this.activePhotos.delete(id);this.positions.delete(id);
    }
    clearPhotos(preserveSelected=false){
      for(const id of this.activePhotos.keys())if(!preserveSelected||id!==this.selectedId)this.removePhoto(id);
    }
    seedPhotos(){
      const count=Math.max(0,Math.min((this.compact?3:4)*this.density.photos,this.entities.filter(e=>this.isTransient(e)).length)-this.activePhotos.size);
      const live=this.entities.filter(e=>e.motionSrc&&this.isTransient(e)&&!this.activePhotos.has(e.id));
      const first=live[Math.floor(Math.random()*live.length)];
      const seeded=count&&first&&this.spawnPhoto(.05,first.id)?1:0;
      for(let i=seeded;i<count;i++)this.spawnPhoto(i===0?.05:i/count*.78);
      this.nextPhotoAt=this.photoClock+(.65+Math.random()*.45)/this.density.photos;
    }
    photoVisual(photo){
      const progress=clamp((photo.age-.30)/(photo.duration-.30),0,1);
      const maximized=photo.id===this.selectedId;
      const width=maximized?photo.peakWidth:photo.endWidth+(photo.peakWidth-photo.endWidth)*(1-ease(progress));
      const opacity=maximized?1:ease(clamp(photo.age/PHOTO_FADE_IN,0,1))*(1-ease(clamp((progress-.66)/.34,0,1)));
      return {progress,width,height:width*.75,opacity};
    }
    photoSizeBase(reserve=false){
      const base=this.compact?clamp(this.w*.27,76,104):clamp(this.w*.17,125,185);
      return base*(reserve?1:Math.pow(this.density.photos,-.30));
    }
    photoClearance(point,visual,occupied){
      let clearance=Infinity;
      for(const {p,v} of occupied){
        const gapX=Math.abs(point.x-p.x)-(visual.width+v.width)/2;
        const gapY=Math.abs(point.y-p.y)-(visual.height+v.height)/2;
        clearance=Math.min(clearance,Math.max(gapX,gapY));
      }
      return clearance;
    }
    photoPosition(photo,visual,occupied,extra=photo.extra){
      const angle=photo.angle+photo.drift*visual.progress+(this.offset-photo.viewOffset)*.20;
      const findSlot=offset=>{
        const p=this.exteriorPlacement(angle+offset,visual.width,visual.height,extra);
        if(!p||this.photoClearance(p,visual,occupied)<PHOTO_GAP)return null;
        photo.angle+=offset;
        photo.extra=extra;
        return p;
      };
      const preferred=findSlot(0);if(preferred)return preferred;
      // As a card shrinks or the camera moves, find the closest free sector.
      for(let step=1;step<=36;step++)for(const sign of [1,-1]){
        const p=findSlot(sign*step*Math.PI/36);if(p)return p;
      }
      return extra>5?this.photoPosition(photo,visual,occupied,5):null;
    }
    layoutPhotos(){
      const photos=[...this.activePhotos.values()];
      // Place the selected photo first, then prioritize cards with visible links.
      const priority=photo=>photo.id===this.selectedId?2:this.attachmentLinks.has(photo.id)?1:0;
      photos.sort((a,b)=>priority(b)-priority(a));
      const occupied=[];
      for(const photo of photos){
        const v=this.photoVisual(photo);
        const p=this.photoPosition(photo,v,occupied);
        if(p)occupied.push({id:photo.id,p,v});
      }
      return occupied;
    }
    spawnPhoto(initialProgress=0,requestedId=null,sizeScale=1){
      const pool=this.entities.filter(e=>this.isTransient(e)),available=pool.filter(e=>!this.activePhotos.has(e.id));
      if(!available.length||!this.w)return false;
      const availableIds=new Set(available.map(e=>e.id));
      if(requestedId&&!availableIds.has(requestedId))return false;
      this.photoBag=this.photoBag.filter(id=>pool.some(e=>e.id===id));
      let candidates=this.photoBag.filter(id=>availableIds.has(id));
      if(!candidates.length){
        this.photoBag=available.map(e=>e.id);
        for(let i=this.photoBag.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[this.photoBag[i],this.photoBag[j]]=[this.photoBag[j],this.photoBag[i]];}
        candidates=[...this.photoBag];
      }
      const id=requestedId||candidates.find(id=>id!==this.lastPhotoId)||candidates[0],entity=pool.find(e=>e.id===id);
      const duration=4.8+Math.random()*1.5,sizeFactor=(.90+Math.random()*.16)*sizeScale,peakWidth=this.photoSizeBase()*sizeFactor;
      const initialAge=duration*initialProgress;
      const photo={id,serial:++this.photoSerial,age:entity.motionSrc?Math.min(initialAge,PHOTO_FADE_IN):initialAge,duration,sizeFactor,peakWidth,endWidth:peakWidth*.13,viewOffset:this.offset};
      const occupied=this.layoutPhotos();
      let chosen=null,bestScore=-Infinity;
      for(let attempt=0;attempt<72*this.density.photos;attempt++){
        const candidate={...photo,angle:Math.random()*TAU,extra:5+Math.random()*25,drift:(Math.random()-.5)*.06};
        const visual=this.photoVisual(candidate),p=this.exteriorPlacement(candidate.angle,visual.width,visual.height,candidate.extra);if(!p)continue;
        let score=this.photoClearance(p,visual,occupied);
        for(const e of this.entities.filter(e=>!this.isTransient(e))){
          const p2=this.positions.get(e.id);if(p2)score=Math.min(score,Math.max(Math.abs(p.x-p2.x)-visual.width/2-45,Math.abs(p.y-p2.y)-visual.height/2-45));
        }
        if(score>bestScore){bestScore=score;chosen=candidate;}
        if(score>PHOTO_GAP+18)break;
      }
      if(!chosen||bestScore<PHOTO_GAP)return false;
      this.photoBag=this.photoBag.filter(v=>v!==id);this.lastPhotoId=id;
      this.activePhotos.set(id,chosen);const node=this.ensureNode(entity);node.dataset.instance=String(chosen.serial);node.classList.add('transient-photo');
      this.photoEvents.push({serial:chosen.serial,id,at:this.photoClock,angle:chosen.angle,peakWidth:chosen.peakWidth});this.photoEvents=this.photoEvents.slice(-80);
      // Assign a link only when a photo appears, then keep it for that instance.
      const linkedCount=[...this.attachmentLinks.values()].filter(link=>link.followsPhoto).length;
      if(id!==this.selectedId&&linkedCount<2)this.createAttachment(chosen,true);
      this.refreshSelection();return true;
    }
    advancePhotos(dt){
      this.photoClock+=dt;
      for(const [id,photo] of this.activePhotos){
        const node=this.nodes.get(id);
        if(id===this.selectedId||node?.matches(':focus-visible'))continue;
        const video=node?.querySelector('.live-motion');
        // Hold the fully visible cover and video at peak size until playback finishes.
        if(photo.age>=PHOTO_FADE_IN&&video&&!video.dataset.finished&&(!video.paused||video.dataset.starting))continue;
        photo.age+=dt;
        if(photo.age>=photo.duration)this.removePhoto(id);
      }
      if(this.photoClock>=this.nextPhotoAt){
        const cap=(this.compact?4:6)*this.density.photos;
        const spawned=this.activePhotos.size<cap&&this.spawnPhoto();
        this.nextPhotoAt=this.photoClock+(spawned?((this.compact?1.25:.85)+Math.random()*.55)/this.density.photos:.15);
      }
    }
    createAttachment(photo,followsPhoto){
      const link={id:++this.attachmentSerial,entityId:photo.id,instance:photo.serial,start:this.signalTime,followsPhoto};
      this.attachmentLinks.set(photo.id,link);this.nodes.get(photo.id)?.classList.add('is-linked');
      this.attachmentEvents.push({event:'connected',instance:photo.serial,at:this.signalTime,id:photo.id});
      this.attachmentEvents=this.attachmentEvents.slice(-100);
    }
    removeAttachment(id){
      const link=this.attachmentLinks.get(id);if(!link)return;
      this.attachmentLinks.delete(id);this.nodes.get(id)?.classList.remove('is-linked');
      this.attachmentEvents.push({event:'disconnected',instance:link.instance,at:this.signalTime,id});
      this.attachmentEvents=this.attachmentEvents.slice(-100);
    }
    ensureSelectedAttachment(){
      const photo=this.activePhotos.get(this.selectedId);
      if(photo&&!this.attachmentLinks.has(photo.id))this.createAttachment(photo,false);
    }
    setSelected(id){
      this.needsDraw=true;
      const previous=this.selectedId,entity=this.entities.find(e=>e.id===id);
      this.selectedId=entity?entity.id:null;
      if(previous&&previous!==this.selectedId&&!this.attachmentLinks.get(previous)?.followsPhoto)this.removeAttachment(previous);
      if(previous&&previous!==this.selectedId&&document.activeElement===this.nodes.get(previous))this.stage.focus({preventScroll:true});
      if(entity&&this.isTransient(entity)&&!this.activePhotos.has(entity.id)){
        // A catalogue selection also receives a visible, held scene instance.
        const cap=(this.compact?4:6)*this.density.photos;
        const releaseSpace=()=>{
          const candidate=[...this.activePhotos.values()].filter(photo=>photo.id!==previous&&photo.id!==this.selectedId)
            .sort((a,b)=>this.photoVisual(b).width-this.photoVisual(a).width)[0];
          if(!candidate)return false;this.removePhoto(candidate.id);return true;
        };
        if(this.activePhotos.size>=cap)releaseSpace();
        let placed=this.spawnPhoto(.07,entity.id);
        while(!placed&&releaseSpace())placed=this.spawnPhoto(.07,entity.id);
        if(!placed)this.spawnPhoto(.07,entity.id,.75);
      }
      this.ensureSelectedAttachment();this.refreshSelection();
    }
    refreshSelection(){
      const related=new Set();if(this.selectedId)for(const edge of this.relations){if(edge.a===this.selectedId)related.add(edge.b);if(edge.b===this.selectedId)related.add(edge.a);}
      for(const [id,node] of this.nodes){node.classList.toggle('selected',id===this.selectedId);node.classList.toggle('is-related',related.has(id));node.setAttribute('aria-pressed',String(id===this.selectedId));}
    }
    setPaused(value){this.paused=value;this.needsDraw=true;this.onChange?.();}
    reset(){this.tilt=-.94;this.roll=.42;this.zoom=1;this.offset=0;this.needsDraw=true;}
    shuffle(){this.clearPhotos(true);this.photoBag=[];this.seedPhotos();this.needsDraw=true;}

    transform(p,phase=0){
      const cp=Math.cos(phase),sp=Math.sin(phase),ct=Math.cos(this.tilt),st=Math.sin(this.tilt),cr=Math.cos(this.roll),sr=Math.sin(this.roll);
      const x=p[0]*cp-p[1]*sp,y=p[0]*sp+p[1]*cp;
      const yy=y*ct-p[2]*st,zz=y*st+p[2]*ct;
      return [x*cr-yy*sr,x*sr+yy*cr,zz];
    }
    project(p){const k=11.5/(11.5-p[2]);const s=this.baseScale*this.zoom;return {x:this.cx+p[0]*s*k,y:this.cy-p[1]*s*k,z:p[2],k};}

    tick(now){
      this.frameId=requestAnimationFrame(t=>this.tick(t));
      if(document.hidden||!this.w||!this.h){this.lastFrame=now;return;}
      if(now-this.lastFrame<30) return;
      const dt=Math.min((now-(this.lastFrame||now))/1000,.08);this.lastFrame=now;
      const motion=!this.paused&&!this.reduced;
      if(!motion&&!this.needsDraw)return;
      if(dt>0)this.fps=this.fps*.97+(1/dt)*.03;
      if(motion){this.motionTime+=dt;this.signalTime+=dt*this.signalSpeed;this.advanceDataLinks();if(!this.press){this.orbitTime+=dt;this.advancePhotos(dt);}}
      this.needsDraw=false;
      this.frames++;this.draw();
    }

    draw(){
      const ctx=this.ctx;if(!ctx||!this.w)return;
      this.fitView();this.updateEnvelopes();
      ctx.setTransform(this.dpr,0,0,this.dpr,0,0);ctx.clearRect(0,0,this.w,this.h);
      const phase=this.rotationPhase;
      for(const star of this.stars){ctx.fillStyle=`rgba(141,185,220,${.11+.06*Math.sin(this.motionTime*.35+star.phase)})`;ctx.fillRect(star.x*this.w,star.y*this.h,star.r,star.r);}

      const project=this.makeProjector(phase);
      this.starRing.draw(ctx,project,this.makeProjector(0),this.envelopeKey,this.w,this.h,this.compact);
      this.drawDataNetwork(project);
      this.drawSurfaceFlow(this.makeProjector(this.offset));

      this.positions.clear();
      this.entities.filter(e=>!this.isTransient(e)).forEach((entity,i,items)=>{
        const angle=i/items.length*TAU+.24+phase;
        const radius=3.05+.17*Math.sin(i*2.4),height=.25+.18*Math.sin(i*1.6);
        const p=this.project(this.transform([radius*Math.cos(angle),radius*Math.sin(angle),height]));
        const scale=clamp(Math.pow(p.k,1.65)*(this.compact?.67:1),this.compact?.57:.72,this.compact?1.06:1.40);
        const halfW=this.photoBaseWidth*scale/2,halfH=halfW+6;
        this.positions.set(entity.id,{...p,x:clamp(p.x,halfW+8,this.w-halfW-8),y:clamp(p.y,48+halfH,this.h-35-halfH)});
      });
      for(const {id,p} of this.layoutPhotos())this.positions.set(id,p);
      this.drawRelations();
      const canPlay=!this.paused&&!this.reduced&&!document.hidden;
      let stageBounds;
      for(const [id,node]of this.nodes){
        const video=node.querySelector('.live-motion');
        const p=this.positions.get(id);if(!p){syncLiveCard(video,false);node.style.visibility='hidden';node.tabIndex=-1;continue;}
        const photo=this.activePhotos.get(id);
        if(photo){
          const visual=this.photoVisual(photo),scale=visual.width/this.photoBaseWidth;
          node.style.transform=`translate3d(${p.x}px,${p.y}px,0) translate(-50%,-50%) scale(${scale.toFixed(4)})`;
          node.style.opacity=String(visual.opacity);node.style.visibility='visible';node.style.zIndex=String(220+Math.round(visual.width));
          const usable=visual.width>=42&&visual.opacity>.18;
          node.style.pointerEvents=usable?'auto':'none';node.tabIndex=usable?0:-1;
          if(video){
            if(canPlay)stageBounds??=this.stage.getBoundingClientRect();
            const onScreen=stageBounds&&stageBounds.top+p.y+visual.height/2>0&&stageBounds.top+p.y-visual.height/2<innerHeight;
            syncLiveCard(video,!!onScreen&&visual.opacity>.18);
          }
          continue;
        }
        const scale=clamp(Math.pow(p.k,1.65)*(this.compact?.67:1),this.compact?.57:.72,this.compact?1.06:1.40);
        node.style.transform=`translate3d(${p.x}px,${p.y}px,0) translate(-50%,-50%) scale(${scale.toFixed(4)})`;
        node.style.zIndex=String(120+Math.round(p.z*20));node.style.opacity=String(this.selectedId&&id!==this.selectedId&&!node.classList.contains('is-related')?.39:clamp(.78+p.z*.07,.51,1));
        node.style.visibility='visible';node.tabIndex=0;
      }
    }

    drawDataNetwork(project){
      const ctx=this.ctx;ctx.save();ctx.globalCompositeOperation='lighter';
      for(const link of this.dataLinks.slice(-this.dataLinkLimit)){
        const age=this.signalTime-link.start,progress=clamp(age/link.duration,0,1);
        const alpha=ease(clamp(age/.26,0,1))*(1-ease(clamp((progress-.73)/.27,0,1)))*link.strength;
        if(alpha<.01)continue;
        const wa=this.networkNodes[link.a].p,wb=this.networkNodes[link.b].p,a=project(wa),b=project(wb);
        if(Math.hypot(a.x-b.x,a.y-b.y)>clamp(this.w*.11,38,100))continue;
        const depth=clamp((a.z+b.z+8)/16,.2,1),strength=alpha*(.24+depth*.45);
        ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.strokeStyle=`rgba(177,111,255,${strength*.13})`;ctx.lineWidth=4.2;ctx.stroke();
        ctx.strokeStyle=`rgba(185,118,255,${strength*.79})`;ctx.lineWidth=.9;ctx.stroke();
        for(const p of [a,b]){const r=4.5*p.k;ctx.globalAlpha=strength*.72;ctx.drawImage(this.glows.purple,p.x-r,p.y-r,r*2,r*2);}
        const t=ease(progress),p=project(wa.map((v,i)=>v+(wb[i]-v)*t)),radius=7.5*p.k;
        ctx.globalAlpha=strength;ctx.drawImage(this.glows.purple,p.x-radius,p.y-radius,radius*2,radius*2);
        ctx.globalAlpha=1;ctx.fillStyle=`rgba(234,199,255,${strength})`;ctx.beginPath();ctx.arc(p.x,p.y,1.3*p.k,0,TAU);ctx.fill();
      }
      ctx.restore();
    }

    drawSurfaceFlow(project){
      const ctx=this.ctx;this.flowHeads=[];ctx.save();ctx.globalCompositeOperation='lighter';
      this.flowLanes.forEach((lane,laneIndex)=>{
        const count=this.compact?1:lane.count,segments=this.compact?8:12;
        for(let index=0;index<count;index++){
          const angle=this.signalTime*this.outerRotationSpeed/lane.period*TAU+lane.offset+index/count*TAU,head=project(this.torusPoint(angle,lane.v,1.08));
          const depth=clamp((head.z+4)/8,0,1),light=.35+depth*.65,color=laneIndex%3===1?'160,163,255':'111,220,255';
          for(let part=0;part<segments;part++){
            const t0=part/segments,t1=(part+1)/segments;
            const a=project(this.torusPoint(angle-lane.trail*(1-t0),lane.v,1.08)),b=project(this.torusPoint(angle-lane.trail*(1-t1),lane.v,1.08));
            ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.strokeStyle=`rgba(${color},${Math.pow(t1,1.7)*light*.85})`;ctx.lineWidth=(.35+t1*1.3)*head.k;ctx.stroke();
          }
          const radius=(8+depth*4)*head.k;ctx.globalAlpha=light;ctx.drawImage(laneIndex%3===1?this.glows.purple:this.glows.blue,head.x-radius,head.y-radius,radius*2,radius*2);
          ctx.globalAlpha=1;ctx.fillStyle=`rgba(215,248,255,${.60+depth*.4})`;ctx.beginPath();ctx.arc(head.x,head.y,1.5*head.k,0,TAU);ctx.fill();
          this.flowHeads.push({id:laneIndex+'-'+index,lane:laneIndex,angle,period:lane.period,x:head.x,y:head.y,z:head.z});
        }
      });
      ctx.restore();
    }

    drawRelations(){
      const ctx=this.ctx;ctx.save();ctx.globalCompositeOperation='lighter';
      for(const link of this.attachmentLinks.values()){
        const photo=this.activePhotos.get(link.entityId);if(!photo||photo.serial!==link.instance)continue;
        const geometry=this.attachmentGeometry(photo);if(!geometry)continue;
        const {anchor:a,target:b}=geometry,alpha=this.photoVisual(photo).opacity;
        ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.lineWidth=4;ctx.strokeStyle=`rgba(184,111,255,${alpha*.14})`;ctx.stroke();
        ctx.lineWidth=1.1;ctx.strokeStyle=`rgba(205,147,255,${alpha*.94})`;ctx.stroke();
        const pulse=((this.signalTime-link.start)*.5)%1,p={x:a.x+(b.x-a.x)*pulse,y:a.y+(b.y-a.y)*pulse};
        ctx.globalAlpha=alpha;ctx.drawImage(this.glows.purple,p.x-7,p.y-7,14,14);
        ctx.drawImage(this.glows.purple,a.x-4,a.y-4,8,8);ctx.drawImage(this.glows.purple,b.x-4,b.y-4,8,8);ctx.globalAlpha=1;
      }
      ctx.restore();
    }
    attachmentGeometry(photo){
      const visual=this.photoVisual(photo),p=this.positions.get(photo.id);if(!p||!this.bodyEnvelope)return null;
      const anchor=this.nearestRingPoint(p),dx=anchor.x-p.x,dy=anchor.y-p.y;
      const t=Math.min(Math.abs(dx)>1e-6?visual.width*.5/Math.abs(dx):Infinity,Math.abs(dy)>1e-6?visual.height*.5/Math.abs(dy):Infinity);
      const target={x:p.x+dx*t,y:p.y+dy*t},length=Math.hypot(target.x-anchor.x,target.y-anchor.y);
      return {anchor,target,length};
    }

    snapshot(){return {outerRotationSpeed:this.outerRotationSpeed,rotationPhase:this.rotationPhase,density:{...this.density},photoLimit:(this.compact?4:6)*this.density.photos,purpleLimit:this.dataLinkLimit,frames:this.frames,motionTime:this.motionTime,signalTime:this.signalTime,signalSpeed:this.signalSpeed,orbitTime:this.orbitTime,paused:this.paused,reduced:this.reduced,selectedId:this.selectedId,entityCount:this.entities.length,fps:this.fps,tilt:this.tilt,offset:this.offset,photoClock:this.photoClock,activePhotos:[...this.activePhotos.values()].map(p=>({id:p.id,instance:p.serial,pinned:p.id===this.selectedId,age:p.age,duration:p.duration,...this.photoVisual(p)})),photoEvents:[...this.photoEvents],torus:{...this.torus},dataLinks:this.dataLinks.map(l=>({id:l.id,a:l.a,b:l.b,length:l.length,age:this.signalTime-l.start,duration:l.duration})),attachmentLinks:[...this.attachmentLinks.values()].map(l=>({id:l.id,entityId:l.entityId,instance:l.instance,persistent:l.entityId===this.selectedId,followsPhoto:l.followsPhoto,age:this.signalTime-l.start,geometry:this.activePhotos.has(l.entityId)?this.attachmentGeometry(this.activePhotos.get(l.entityId)):null})),attachmentEvents:[...this.attachmentEvents],flowHeads:[...this.flowHeads]};}
  }
  window.EngineScene=EngineScene;
})();

const EngineScene = window.EngineScene;

(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const svg=body=>`<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  const icons={
    pause:svg('<path d="M8 5v14M16 5v14" stroke-width="3"/>'),play:svg('<path d="m8 5 11 7-11 7Z"/>'),reset:svg('<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6"/>'),
    shuffle:svg('<path d="M4 6h3c4 0 6 12 10 12h3M4 18h3c1.5 0 3-2 4-4M14 9c1-2 2-3 3-3h3M17 3l3 3-3 3M17 15l3 3-3 3"/>'),
    grid:svg('<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>'),
    upload:svg('<path d="M12 16V3m-4 4 4-4 4 4M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/>'),
    back:svg('<path d="m14 5-7 7 7 7"/>'),forward:svg('<path d="m10 5 7 7-7 7"/>'),close:svg('<path d="m6 6 12 12M6 18 18 6"/>'),search:svg('<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>'),
    expand:svg('<path d="M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6"/>'),drag:svg('<path d="M12 3v18M3 12h18M9 6l3-3 3 3m-6 12 3 3 3-3M6 9l-3 3 3 3m12-6 3 3-3 3"/>'),
    ring:svg('<ellipse cx="12" cy="12" rx="10" ry="6" transform="rotate(-24 12 12)"/><ellipse cx="12" cy="12" rx="5" ry="2.5" transform="rotate(-24 12 12)"/>')
  };
  function mountIcons(root=document){root.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icons[el.dataset.icon]||'');}
  mountIcons();

  // A source adapts its records to common entities. View rendering is dispatched by type.
  // This demo registers only the photo adapter; the engine is still the shared visual shell.
  const contentTypes=new Map();
  function registerContentType(type,adapter){
    if(!type||typeof adapter?.normalize!=='function'||typeof adapter?.renderNode!=='function'||typeof adapter?.renderDetail!=='function')throw new Error('A content type needs a normalizer, node renderer and detail renderer.');
    contentTypes.set(type,adapter);
  }
  function adaptItems(type,items){
    const adapter=contentTypes.get(type);if(!adapter)throw new Error(`Unknown content type: ${type}`);
    return items.map((item,index)=>({...adapter.normalize(item,index),type}));
  }
  registerContentType('photo',{
    label:'照片',
    normalize:(item,index)=>({...item,id:String(item.id??'photo_'+index),title:String(item.title??'未命名照片'),category:item.category||'照片',tags:Array.isArray(item.tags)?item.tags:[]}),
    renderNode:entity=>`<img src="${esc(entity.src)}" alt="${esc(entity.title)}" draggable="false">${entity.motionSrc?`<video class="live-motion" muted playsinline preload="none" data-src="${esc(entity.motionSrc)}" aria-hidden="true"></video><span class="live-badge">Live</span>`:''}<span class="node-tooltip">${esc(entity.title)}</span>`,
    renderDetail:photoHTML,
    renderListPreview:entity=>`<img src="${esc(entity.src)}" alt="${esc(entity.title)}">`,
    listSubtitle:entity=>entity.category,
    searchText:entity=>[entity.title,entity.category,...entity.tags].join(' ')
  });

  const stillSamples=window.DEMO_PHOTOS||[];
  const liveSamples=__LOCAL_LIVE_SAMPLES__;
  const samplePhotos=adaptItems('photo',[...liveSamples,...stillSamples.slice(0,Math.max(0,stillSamples.length-liveSamples.length))]);
  let photos=[],entities=[],relations=[],selectedId=null,history=[],fullPhotoIndex=0,toastTimer,imported=false;
  let importBatch=0,localPhotos=[];
  let archiveMode=false,recommendationRequest=null;
  const scene=new EngineScene({
    stage:$('stage'),canvas:$('sceneCanvas'),nodeLayer:$('nodeLayer'),
    renderNode:entity=>contentTypes.get(entity.type)?.renderNode(entity)||esc(entity.title),
    onSelect:selectSceneEntity,onChange:updateMotionUI
  });

  function photoRelations(items){
    const edges=[],seen=new Set();
    const add=(a,b)=>{const key=[a,b].sort().join('|');if(a!==b&&!seen.has(key)){seen.add(key);edges.push({a,b,kind:'demo',basis:'同类照片'});}};
    items.forEach((item,index)=>{
      const candidates=items.filter(other=>other.id!==item.id&&other.category===item.category);
      candidates.slice(0,2).forEach(other=>add(item.id,other.id));
      if(!candidates.length&&items.length>1)add(item.id,items[(index+1)%items.length].id);
    });
    return edges;
  }
  function setCatalog(items,edges,preservePhotos=false){
    entities=[...items];const ids=new Set(entities.map(entity=>entity.id));
    relations=edges.filter(edge=>ids.has(edge.a)&&ids.has(edge.b));
    if(selectedId&&!ids.has(selectedId)){selectedId=null;history=[];scene.setSelected(null);}
    scene.setEntities(entities,relations,preservePhotos);
    if(!preservePhotos){renderDetail();updateMotionUI();}
  }
  function rebuildEntities(){
    $('photoCount').textContent=String(photos.length);
    $('sourceLabel').textContent=archiveMode?'照片档案':imported?'本地照片':!photos.length?'正在读取照片档案':liveSamples.length?'照片 · 含实况':'照片';
    setCatalog(photos,archiveMode?[]:photoRelations(photos));
  }
  function setPhotoSource(items,useArchive=false){
    archiveMode=useArchive;
    photos=items;
    if($('photoDialog').open)$('photoDialog').close();
    selectedId=null;history=[];scene.setSelected(null);
    rebuildEntities();
    if($('listDialog').open)renderList($('nodeSearch').value);
  }
  const getEntity=id=>entities.find(entity=>entity.id===id);
  function selectSceneEntity(id){if(id===selectedId)cancelSelection();else selectEntity(id);}
  function selectEntity(id,pushHistory=true){
    const entity=getEntity(id);if(!entity)return;
    clearTimeout(toastTimer);$('toast').classList.remove('visible');
    if(pushHistory&&selectedId&&selectedId!==id){history.push(selectedId);if(history.length>10)history.shift();}
    selectedId=id;scene.setSelected(id);renderDetail();updateMotionUI();
    if(document.activeElement?.matches('.data-node:focus-visible')){$('detailEyebrow').tabIndex=-1;$('detailEyebrow').focus({preventScroll:true});}
    $('detailContent').scrollTop=0;
    if(matchMedia('(max-width:850px)').matches)document.querySelector('.detail-panel').scrollIntoView({behavior:scene.reduced?'auto':'smooth',block:'start'});
  }
  function goOverview(){selectedId=null;history=[];scene.setSelected(null);renderDetail();updateMotionUI();}
  function cancelSelection(){if(!selectedId)return;goOverview();toast('已取消选中，将从原进度继续展示');}
  function goBack(){const previous=history.pop();if(previous&&getEntity(previous))selectEntity(previous,false);else goOverview();}
  function motionLabel(){return scene.reduced?'静态浏览':scene.paused?'动效已暂停':'随机展示';}
  function updateMotionUI(){
    const stopped=scene.paused||scene.reduced;
    $('motionButton').innerHTML=`${stopped?icons.play:icons.pause}<span>${scene.reduced?'静态浏览':stopped?'继续动效':'暂停动效'}</span>`;
    $('motionButton').setAttribute('aria-pressed',String(stopped));
    $('sceneMode').innerHTML=`<i></i>${motionLabel()}`;
    $('sceneGuide').innerHTML=selectedId?`${icons.ring}已固定 · 紫线持续连接<span class="guide-separator"></span>再点照片或 Esc 取消`:scene.reduced?`${icons.drag}静态浏览<span class="guide-separator"></span>点击「换一批」更换照片`:scene.paused?`${icons.drag}动效已暂停<span class="guide-separator"></span>点击「继续动效」恢复`:`${icons.drag}部分照片随紫线一起淡出<span class="guide-separator"></span>点击可固定查看`;
    $('shuffleButton').disabled=!photos.length;
    $('renderStatus').textContent='随机照片 · 稀疏紫线';
    if($('overviewMotionState'))$('overviewMotionState').textContent=motionLabel();
    document.body.dataset.paused=String(stopped);
  }
  function toast(message){clearTimeout(toastTimer);$('toast').textContent=message;$('toast').classList.add('visible');toastTimer=setTimeout(()=>$('toast').classList.remove('visible'),3500);}
  function overviewHTML(){return `
    <div class="overview-heading"><span class="overview-mark">${icons.ring}</span><div><h2>星环相册</h2><p><span class="status-pill"><i></i><span id="overviewMotionState">${motionLabel()}</span></span></p></div></div>
    <p class="overview-description">照片在星环外随机出现，部分照片从出现到淡出都连着紫线。点击照片，在这里展开详情。</p>
    <div class="mini-stats"><div class="mini-stat"><strong>${String(photos.length).padStart(2,'0')}</strong><span>当前照片</span></div><div class="mini-stat"><strong>随机</strong><span>展示方式</span></div></div>
    <div class="section-head"><h3>探索方式</h3><span>点击或轻触</span></div>
    <div class="demo-notice">点击照片放大至最大尺寸并固定，紫线持续连接圆环。<br>再次点击选中照片即可取消，使用“换一批”更换其他照片。</div>
    <button class="button" data-action="open-list" style="margin-top:14px">${icons.grid}浏览照片列表</button>
    <button class="button archive-source-button" data-action="archive-source">${archiveMode?'切换到'+(imported?'导入照片':'照片'):'浏览档案照片'}</button>
    <p class="quiet-text">当前接入照片内容。可以导入自己的照片试用，文件仅保留在当前页面。</p>`;}
  async function switchArchiveSource(button){
    const batch=++importBatch;
    if(archiveMode){
      setPhotoSource(imported?adaptItems('photo',localPhotos):[...samplePhotos]);
      return;
    }
    button.disabled=true;
    try {
      await loadArchiveSource(batch,true);
    } finally {
      button.disabled=false;
    }
  }
  async function loadArchiveSource(batch,notifyUnavailable=false){
    try {
      // Whole library, random order. The old fixed 20 made the ring look like it
      // held only 20 photos.
      const items=await api.ringSample();
      if(batch!==importBatch)return;
      if(items.length)setPhotoSource(adaptItems('photo',items.map(archiveItem)),true);
      else if(notifyUnavailable)toast('照片档案里还没有可浏览的照片');
    } catch {
      if(batch===importBatch&&notifyUnavailable)toast('照片档案暂时不可用');
    } finally {
      // Built-in illustrations are a fallback ONLY when the archive is empty;
      // never mix them into a real library.
      if(batch===importBatch&&!photos.length)setPhotoSource([...samplePhotos]);
    }
  }
  function archiveItem(photo){
    return {...photo,src:photo.thumbnailUrl,previewSrc:photo.previewUrl};
  }  function showRecommendation(section,photos,currentId){
    const cards=photos.map(photo=>`<button type="button" class="photo-recommendation-card" data-similar-id="${esc(photo.id)}">
        <img src="${esc(photo.src)}" alt="" loading="lazy" decoding="async">
        <span>${esc(photo.title)}</span>
        ${photo.score!=null?`<small class="similar-score">相似 ${(photo.score*100).toFixed(0)}%</small>`:''}
      </button>`).join('');
    section.innerHTML=`<h3>相似照片 ${photos.length>1?`<small>按画面相似度排序</small>`:''}</h3>
      <div class="photo-recommendation-list">${cards}</div>`;
    section.hidden=false;
    section.querySelectorAll('[data-similar-id]').forEach(button=>{
      button.addEventListener('click',()=>{
        const id=button.getAttribute('data-similar-id');
        const photo=photos.find(item=>item.id===id);
        if(!photo)return;
        if(!getEntity(photo.id)){
          if(photos.length>=32){
            const discard=photos.findIndex(item=>item.id!==selectedId&&!history.includes(item.id));
            if(discard>=0)photos.splice(discard,1);
          }
          photos.push(adaptItems('photo',[photo])[0]);
          setCatalog(photos,[],true);
          $('photoCount').textContent=String(photos.length);
        }
        selectEntity(photo.id);
        $('detailContent').querySelector('.photo-title')?.focus({preventScroll:true});
      });
    });
  }
  function loadRecommendation(section,entity){
    if(archiveMode){
      const controller=new AbortController();
      recommendationRequest=controller;
      // Visual similarity from the stored embeddings; falls back to time inside the API.
      api.similarAlbumPhotos(entity.id,6,controller.signal).then(result=>{
        if(controller.signal.aborted)return;
        const items=(result?.items||[]).filter(item=>item.id!==entity.id);
        if(items.length)showRecommendation(section,items.map(archiveItem),entity.id);
      }).catch(()=>{/* Leave the optional card hidden when the index is unavailable. */});
    } else if(!imported){
      const photo=DEMO_PHOTO_RECOMMENDATIONS[entity.id]?.map(getEntity).find(Boolean);
      if(photo)showRecommendation(section,[photo],entity.id);
    }
  }
  function photoHTML(entity){
    const media=entity.motionSrc
      ? `<video class="live-preview" controls playsinline preload="none" poster="${esc(entity.src)}" src="${esc(entity.motionSrc)}" aria-label="播放实况照片"></video>`
      : `<img src="${esc(entity.previewSrc||entity.src)}" alt="${esc(entity.title)}">`;
    return `<div class="photo-preview">${media}<button class="preview-expand" data-action="fullscreen">${icons.expand}全屏预览</button></div>
    <h2 class="photo-title" tabindex="-1">${esc(entity.title)}</h2>
    <div class="tag-list">${[entity.category,...(entity.tags||[])].filter(Boolean).slice(0,4).map(tag=>`<span class="tag">${esc(tag)}</span>`).join('')}</div>
    <section class="photo-recommendation" aria-label="AI 推荐" hidden></section>
    <p class="photo-credit">${archiveMode?'照片档案':entity.local?esc(entity.credit==='本机实况测试样本'?entity.credit:'本地导入 · 仅当前页面可见'):`${esc(entity.credit)}<br><a href="${esc(entity.sourceUrl)}" target="_blank" rel="noopener noreferrer">查看摄影作品与来源 ↗</a>`}</p>`;
  }
  function renderDetail(){
    recommendationRequest?.abort();recommendationRequest=null;
    const entity=getEntity(selectedId),adapter=entity&&contentTypes.get(entity.type);
    $('detailEyebrow').textContent=entity?`${adapter?.label||'对象'}详情`:'相册概览';
    $('overviewButton').hidden=!entity;$('backButton').hidden=!history.length;
    $('detailContent').innerHTML=entity?(adapter?.renderDetail(entity)||`<h2>${esc(entity.title)}</h2>`):overviewHTML();
    const recommendation=$('detailContent').querySelector('.photo-recommendation');
    if(recommendation)loadRecommendation(recommendation,entity);
    $('detailContent').querySelector('.live-preview')?.addEventListener('error',()=>toast('当前浏览器无法播放这段视频，请换用 H.264 MP4。'));
    $('detailContent').scrollTop=0;
  }

  function openList(){renderList();$('nodeSearch').value='';showDialog($('listDialog'));}
  function renderList(query=''){
    const search=query.toLowerCase();
    const list=entities.filter(entity=>String(contentTypes.get(entity.type)?.searchText?.(entity)||entity.title).toLowerCase().includes(search));
    $('listContent').innerHTML=list.length?list.map(entity=>{
      const adapter=contentTypes.get(entity.type);
      return `<button class="list-item" data-select="${esc(entity.id)}">${adapter?.renderListPreview?.(entity)||''}<strong>${esc(entity.title)}</strong><small>${esc(adapter?.listSubtitle?.(entity)||adapter?.label||'对象')}</small></button>`;
    }).join(''):'<p class="quiet-text">没有找到匹配的照片。</p>';
  }
  function showPhoto(id){
    const index=photos.findIndex(photo=>photo.id===id);if(index<0)return;
    fullPhotoIndex=index;updateFullPhoto();showDialog($('photoDialog'));
  }
  function updateFullPhoto(){const photo=photos[fullPhotoIndex];if(!photo)return;$('fullPhoto').src=photo.previewSrc||photo.src;$('fullPhoto').alt=photo.title;$('fullPhotoTitle').textContent=photo.title;$('fullPhotoPosition').textContent=`${fullPhotoIndex+1} / ${photos.length}`;$('fullPhotoViewport').classList.remove('zoomed');}
  function shiftPhoto(delta){if(!photos.length)return;fullPhotoIndex=(fullPhotoIndex+delta+photos.length)%photos.length;updateFullPhoto();}

  document.addEventListener('click',event=>{
    const select=event.target.closest('[data-select]');if(select){if($('listDialog').open)$('listDialog').close();selectEntity(select.dataset.select);return;}
    const close=event.target.closest('[data-close]');if(close){$(close.dataset.close).close();return;}
    const archive=event.target.closest('[data-action="archive-source"]');if(archive){void switchArchiveSource(archive);return;}
    if(event.target.closest('[data-action="fullscreen"]')&&selectedId)showPhoto(selectedId);
    if(event.target.closest('[data-action="open-list"]'))openList();
  });
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.defaultPrevented&&selectedId&&!document.querySelector('dialog[open]')){event.preventDefault();cancelSelection();}});
  $('brandHome').addEventListener('click',event=>{event.preventDefault();goOverview();});
  $('overviewButton').addEventListener('click',cancelSelection);$('backButton').addEventListener('click',goBack);
  $('motionButton').addEventListener('click',()=>{if(scene.reduced){toast('系统已启用减少动态效果；关闭该偏好后可恢复自动运动。');return;}scene.setPaused(!scene.paused);});
  $('resetButton').addEventListener('click',()=>{scene.reset();toast('已恢复初始视角');});
  $('shuffleButton').addEventListener('click',()=>{scene.shuffle();toast(selectedId?'已更换其他照片，选中照片与紫线保持固定':'已随机换入一批照片');});
  $('listButton').addEventListener('click',openList);$('nodeSearch').addEventListener('input',event=>renderList(event.target.value));
  $('helpButton').addEventListener('click',()=>showDialog($('helpDialog')));
  $('previousPhoto').addEventListener('click',()=>shiftPhoto(-1));$('nextPhoto').addEventListener('click',()=>shiftPhoto(1));
  $('zoomPhotoButton').addEventListener('click',()=>$('fullPhotoViewport').classList.toggle('zoomed'));$('fullPhoto').addEventListener('click',()=>$('fullPhotoViewport').classList.toggle('zoomed'));
  $('photoDialog').addEventListener('keydown',event=>{if(event.key==='ArrowLeft'){event.preventDefault();shiftPhoto(-1);}if(event.key==='ArrowRight'){event.preventDefault();shiftPhoto(1);}});
  for(const modal of document.querySelectorAll('dialog'))modal.addEventListener('click',event=>{if(event.target===modal){const rect=modal.getBoundingClientRect();if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)modal.close();}});
  $('importButton').addEventListener('click',()=>$('photoInput').click());
  function replaceLocalPhotos(next){
    const previous=localPhotos;
    localPhotos=next;
    imported=next.length>0;
    setPhotoSource(imported?adaptItems('photo',next):[]);
    $('restoreSamples').hidden=!imported;
    releaseLocalPhotos(previous);
  }
  $('photoInput').addEventListener('change',async event=>{
    const files=[...event.target.files];event.target.value='';if(!files.length)return;
    const batch=++importBatch;
    toast('正在读取本地照片…');
    const {photos:loaded,paired,skippedStills,skippedClips}=await loadLocalPhotos(files,batch);
    if(batch!==importBatch){releaseLocalPhotos(loaded);return;}
    if(!loaded.length){
      toast('请选择可读取的图片。导入实况照片时，请同时选择同名图片和 MOV 或 MP4。');
      if(!photos.length)void loadArchiveSource(batch);
      return;
    }
    replaceLocalPhotos(loaded);
    const skipped=skippedStills+skippedClips;
    toast(`已导入 ${loaded.length} 张，含 ${paired} 张实况${skipped?'；部分文件无法读取、超限或未能配对':''}`);
  });
  $('restoreSamples').addEventListener('click',async()=>{
    const batch=++importBatch;
    replaceLocalPhotos([]);$('helpDialog').close();
    await loadArchiveSource(batch);
    if(batch===importBatch)toast(archiveMode?'已恢复档案照片':'已恢复照片');
  });

  rebuildEntities();
  void loadArchiveSource(importBatch);
  window.CoreEngineDemo={
    getSnapshot:()=>({...scene.snapshot(),selectedId,historyDepth:history.length,photoCount:photos.length,imported,dataTypes:[...new Set(entities.map(entity=>entity.type))],source:archiveMode?'archive':imported?'local':'sample'}),
    version:'star-ring',scene
  };
})();
export {};
