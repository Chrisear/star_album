# 公开儿童成长主题摄影样例（不是私人相册）

这 16 张公开演示照片来自不同儿童，覆盖爬行、学步、穿衣、亲子玩耍、积木、阅读、绘画和生日。样例工具只处理公开照片和模拟日期、地点。

## 来源与许可核实

2026-11-10 逐个打开下表 16 个 Pexels 来源页：均返回 HTTP 200，页面列出了摄影者、可下载的摄影 JPEG、`License: Free` 以及指向 [Pexels License](https://www.pexels.com/license/) 的链接。该许可页也已打开核实：允许免费下载、使用和修改，署名非强制但这里全部保留。**这不是 CC0 或公有领域声明。** 不得贬损可识别人像，不得暗示被摄者/摄影者为产品背书，不得出售未经修改的拷贝，不得在其他 stock/壁纸平台分发，不得作为商标使用。这里只用于本地相册界面的良性公开演示，不声称拥有被摄者身份、家庭关系或额外肖像授权。

来源页发布日期均在 2019–2021 年；可见的相机资料、摄影者署名、公开摄影描述与下载后的联系表共同核对，选定文件均为真实摄影，而非动漫、SVG、AI 图像或占位图。已视觉检查联系表：全部穿着衣物，内容良性无裸露。部分其他候选来源页遇到 403，未采用那些未核实候选。

| 序号 | 演示主题 | 摄影者 / Pexels | 已核实来源页 |
| --- | --- | --- | --- |
| 01 | 穿着毛衣练习爬行 | Pavel Danilyuk | [7220918](https://www.pexels.com/photo/a-toddler-crawling-on-the-floor-7220918/) |
| 02 | 牵着爸爸的手学步 | Yan Krukau | [5791246](https://www.pexels.com/photo/father-and-child-walking-on-the-park-5791246/) |
| 03 | 出门前一起穿鞋 | KATRIN BOLOVTSOVA | [4868544](https://www.pexels.com/photo/mother-wearing-shoes-to-child-4868544/) |
| 04 | 爸爸妈妈帮忙穿衣 | Pavel Danilyuk | [7220924](https://www.pexels.com/photo/parents-dressing-up-their-daughter-7220924/) |
| 05 | 和爸爸一起玩玩具 | George Pak | [7983840](https://www.pexels.com/photo/a-father-playing-with-his-child-7983840/) |
| 06 | 全家一起搭积木 | Pavel Danilyuk | [7220926](https://www.pexels.com/photo/parents-playing-stacks-with-their-daughter-7220926/) |
| 07 | 公园里追逐大泡泡 | king Siberia | [2161681](https://www.pexels.com/photo/children-playing-at-the-park-2161681/) |
| 08 | 阳光下吹泡泡 | Antonius Ferret | [5275827](https://www.pexels.com/photo/girl-making-soap-bubbles-5275827/) |
| 09 | 和妈妈一起读故事 | Ksenia Chernaya | [7299820](https://www.pexels.com/photo/a-woman-and-girl-reading-together-7299820/) |
| 10 | 沙发上的亲子阅读时光 | Tima Miroshnichenko | [5951043](https://www.pexels.com/photo/a-mother-reading-a-book-to-her-children-5951043/) |
| 11 | 用蜡笔画出想象 | Markus Spiske | [2194061](https://www.pexels.com/photo/fashion-person-hands-art-2194061/) |
| 12 | 小伙伴一起画画 | Artem Podrez | [8087934](https://www.pexels.com/photo/kids-drawing-on-white-sheets-8087934/) |
| 13 | 爸爸帮忙穿好靴子 | Keira Burton | [6624483](https://www.pexels.com/photo/black-father-helping-son-to-wear-boots-near-mother-6624483/) |
| 14 | 坐在爸爸肩头看秋天 | Yan Krukau | [5791250](https://www.pexels.com/photo/a-man-carrying-his-child-5791250/) |
| 15 | 和朋友们庆祝生日 | Antoni Shkraba | [6148506](https://www.pexels.com/photo/kids-at-the-birthday-party-6148506/) |
| 16 | 戴上派对帽分享蛋糕 | KATRIN BOLOVTSOVA | [4868637](https://www.pexels.com/photo/children-at-birthday-party-4868637/) |

下载的是来源页公开 JPEG 的完整画幅 `w=1800&fit=max` 缩放版本，不是相机原图；没有裁切或改造人物。原始公开下载链接和实际 rendition 下载链接分别记录为 `published_download_url` 与 `download_url`；SHA256 对应实际下载文件。

## 准备与离线验证

仅使用现有 API 虚拟环境中的 Pillow 和 Python 标准库，不安装全局工具：

```powershell
# 唯一显式联网模式，初次下载16张并写署名manifest/sidecar
.\apps\api\.venv\Scripts\python.exe scripts/prepare_growth_album.py --download

# 完全离线：验证manifest和每张JPEG的SHA256，重建同一archive和联系表
.\apps\api\.venv\Scripts\python.exe scripts/prepare_growth_album.py

# 单测只有临时合成色块JPEG/Mock，不访问网络
.\apps\api\.venv\Scripts\python.exe -m unittest discover -s apps/api/tests -p test_growth_album.py -v
```

[准备脚本](../scripts/prepare_growth_album.py) 不扫描文件夹；只读选定 manifest 所列的受限相对路径，拒绝路径逃逸、非 HTTPS/非 Pexels 来源、缺少许可/署名、无效 SHA256、非 JPEG 和重复条目。没有 `--download` 就绝不联网；manifest 缺失时明确提示显式准备，已存在 manifest 对应源图缺失或散列不符时，即使指定 `--download` 也报错，不会悄悄覆盖损坏缓存。每张成功下载有独立 sidecar，初次下载中断后可显式续跑，不会重复下载已核验文件。

[离线单测](../apps/api/tests/test_growth_album.py) 覆盖显式下载门控、缓存篡改/缺图、路径逃逸、署名/URL/散列契约、Mock 下载与 sidecar 续传、非 JPEG 拒绝、现代 archive schema、32/2×count WebP、模拟三城轮转和零事件草稿。

## 本地产物与对接契约

- [manifest](../data/benchmarks/growth-sample-photos/manifest.json)：顶层数组，16 条；每条保存 `filename`（相对 manifest）、`title`、`source_url`、`download_url`、`published_download_url`、`license`、`license_url`、`source_credit`、`sha256`、`tags`、`demo_place`、核实日期和演示声明。
- [现代 archive](../.local-run/album-growth-samples/archive/album.sqlite3)：16 张照片；同目录 `media/` 下 32 个 WebP，每张 360/1440 两档、最长边不超过该值。
- [联系表](../.local-run/album-growth-samples/contact-sheet.jpg)：4×4、完整画幅缩略图，标有照片 ID、摄影者、Pexels 与不同儿童声明；供父 agent 视觉验收。
- [演示声明](../.local-run/album-growth-samples/PUBLIC_SAMPLE_NOTICE.json)：保存显式声明、模型标识、照片数量和模拟地点。

`info.model = public-child-growth-photo-samples-manual-v1`、`is_demo = 1`、`event_rebuild_id = NULL`。`event_drafts` 和 `event_draft_photos` 均保持空表；人工主题只是兼容 schema 的手工编号，不是 AI 结果，也不要求前端展示。

模拟日期仅为 2026 年 7–9 月 UI 演示排序，不使用 EXIF 拍摄日期。三地按图片顺序逐图轮转，标签均含“模拟地点”，**不代表真实拍摄地**：

| label | latitude | longitude |
| --- | --- | --- |
| 示例 · 杭州（模拟地点） | 30.2741 | 120.1551 |
| 示例 · 上海（模拟地点） | 31.2304 | 121.4737 |
| 示例 · 北京（模拟地点） | 39.9042 | 116.4074 |

照片标题逐图标明“不同儿童，非真实成长史；日期/地点模拟”。不要把这组图片当成同一孩子的成长档案，不要据此生成真实身份、地点、年龄、成长里程碑或 AI 事件。

数据与本地 archive 已在项目忽略范围内，不作为图库镜像提交。默认入口、API、前端、process 脚本和模型目录均未由本工作修改；主 agent 负责接线。
