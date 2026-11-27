export const v012Markup = `
<div class="app-shell">
<header class="topbar">
<a aria-label="星环相册，返回概览" class="brand" href="#" id="brandHome">
<span class="brand-symbol"><svg aria-hidden="true" viewBox="0 0 36 36"><path fill-rule="evenodd" d="M2 18a16 10 0 1 0 32 0 16 10 0 1 0-32 0Zm8 0a8 4 0 1 1 16 0 8 4 0 1 1-16 0Z" transform="rotate(-24 18 18)"/></svg></span>
<span><strong>星环相册</strong><small>沉浸式照片浏览</small></span>
</a>
<div aria-label="当前内容来源" class="filters source-summary" role="status">
<span class="source-summary-label" id="sourceLabel">正在读取照片档案</span>
<span class="source-count"><strong id="photoCount">0</strong> 张</span>
</div>
<div class="top-actions">

<button aria-label="导入本地照片" class="button import-button" id="importButton"><span data-icon="upload"></span><span>导入照片</span></button>
<input accept="image/jpeg,image/png,image/webp,image/avif,image/gif,image/heic,image/heif,video/quicktime,video/mp4,.heic,.heif,.mov,.mp4" hidden="" id="photoInput" multiple="" type="file"/>
</div>
</header>
<main class="workspace">
<section aria-label="甜甜圈星环" class="scene-panel">
<div class="scene-heading"><div><span class="eyebrow">关联空间</span><h1>甜甜圈星环<span class="title-dot">.</span></h1></div><span class="scene-mode" id="sceneMode"><i></i>自动流转</span></div>
<div aria-label="三维数据场景，可拖动旋转；点击照片放大固定并保持紫线连接，再次点击取消，也可通过照片列表选择照片" class="stage" id="stage" tabindex="0">
<canvas aria-hidden="true" id="sceneCanvas"></canvas>
<div class="node-layer" id="nodeLayer"></div>
<div class="scene-fallback" hidden="" id="sceneFallback">当前环境无法绘制场景，请通过下方“照片列表”继续浏览。</div>
</div>
<div class="scene-guide" id="sceneGuide"><span data-icon="drag"></span>拖动旋转<span class="guide-separator"></span>点击照片，展开详情</div>
<div aria-label="场景控制" class="scene-toolbar">
<button aria-pressed="false" id="motionButton"><span data-icon="pause"></span><span>暂停动效</span></button>
<span class="toolbar-divider"></span>
<button id="resetButton"><span data-icon="reset"></span><span>重置视角</span></button>
<button id="shuffleButton"><span data-icon="shuffle"></span><span>换一批</span></button>
<button id="listButton"><span data-icon="grid"></span><span>照片列表</span></button>
</div>
<div class="scene-footer"><span><i class="legend-dot photo-dot"></i>当前内容 · 照片</span><span id="renderStatus">随机照片 · 稀疏紫线</span></div>
</section>
<aside aria-label="对象详情" class="detail-panel">
<div class="detail-topbar"><span aria-live="polite" class="eyebrow" id="detailEyebrow">相册概览</span><div class="detail-nav"><button aria-label="返回上一对象" class="icon-button" hidden="" id="backButton" title="返回上一对象"><span data-icon="back"></span></button><button aria-label="取消选中并返回概览" class="icon-button" hidden="" id="overviewButton" title="取消选中并返回概览"><span data-icon="close"></span></button></div></div>
<div class="detail-content" id="detailContent"></div>
<div class="detail-footnote"><i></i><span>紫色连线用于场景展示</span></div>
</aside>
</main>
<footer class="app-footer"><span><span class="footer-indicator"></span>所有展示在本地运行</span><span>星环相册 · 照片浏览</span><button id="helpButton">使用说明 <span>↗</span></button></footer>
</div>
<dialog class="modal list-modal" id="listDialog"><div class="modal-heading"><div><span class="eyebrow">当前内容</span><h2>照片列表</h2></div><button aria-label="关闭照片列表" class="icon-button" data-close="listDialog"><span data-icon="close"></span></button></div><label class="search-box"><span data-icon="search"></span><input aria-label="搜索照片" id="nodeSearch" placeholder="搜索照片或标签"/></label><div class="list-grid" id="listContent"></div></dialog>
<dialog class="modal photo-modal" id="photoDialog"><div class="photo-modal-bar"><span id="fullPhotoTitle"></span><div><button aria-label="放大或还原照片" class="icon-button" id="zoomPhotoButton" title="放大或还原"><span data-icon="expand"></span></button><button aria-label="关闭大图" class="icon-button" data-close="photoDialog"><span data-icon="close"></span></button></div></div><div class="full-photo-viewport" id="fullPhotoViewport"><img alt="" id="fullPhoto"/></div><div class="photo-modal-footer"><button class="button" id="previousPhoto"><span data-icon="back"></span>上一张</button><span id="fullPhotoPosition"></span><button class="button" id="nextPhoto">下一张<span data-icon="forward"></span></button></div></dialog>
<dialog class="modal help-modal" id="helpDialog"><div class="modal-heading"><div><span class="eyebrow">星环相册</span><h2>开始探索</h2></div><button aria-label="关闭使用说明" class="icon-button" data-close="helpDialog"><span data-icon="close"></span></button></div><div class="help-content"><p>照片会在甜甜圈星环外随机出现、缩小并淡出，部分照片从出现起就连着紫线，连线随照片一起淡出。</p><ul><li><strong>查看照片。</strong>点击照片后会放大并固定，紫线持续连接星环。再次点击同一张照片或点击场景空白处即可取消。点击“换一批”时，当前选中的照片会保留。</li><li><strong>调整视角。</strong>拖动背景旋转星环，滚轮或双指缩放。暂停动效后，可点击“换一批”手动更换照片。</li><li><strong>导入照片。</strong>实况照片请同时选择同名封面和 MOV 或 MP4。轮播时静音播放，详情可手动播放。文件仅在当前页面读取。刷新或点击“恢复默认照片来源”可返回默认照片来源。</li></ul><div class="help-note">星环默认读取与相册浏览相同的照片档案。</div><button class="button" hidden="" id="restoreSamples">恢复默认照片来源</button></div></dialog>
<div aria-live="polite" class="toast" id="toast" role="status"></div>


`;
