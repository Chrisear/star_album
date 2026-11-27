import type { GrowthPosterTheme } from '@core-engine/contracts';

type Theme = {
  id: GrowthPosterTheme;
  label: string;
  family: 'keepsake' | 'routine' | 'motion' | 'play' | 'party';
  hue: number;
  matches: RegExp;
  artwork: string;
};

export const growthPosterThemes: readonly Theme[] = [
  { id: 'birth', label: '出生', family: 'keepsake', hue: 343, matches: /出生(?!后|第|满|\s*\d)|降生|新生儿|来到(这个)?世界|初次见面|产房/,
    artwork: 'M24 40 9 26a9 9 0 0 1 15-10 9 9 0 0 1 15 10ZM8 11h8m-4-4v8m22-4h6m-3-3v6' },
  { id: 'full-month', label: '满月', family: 'keepsake', hue: 38, matches: /满月|满一月|一个月纪念|第一个月/,
    artwork: 'M30 8a16 16 0 1 0 10 22A16 16 0 0 1 30 8Zm5 4v10m-5-5h10M9 9v6m-3-3h6' },
  { id: 'feeding', label: '吃饭与辅食', family: 'routine', hue: 29, matches: /吃饭|辅食|第一口|喂(奶|饭)|喝奶|米糊|餐椅|围兜|自己吃/,
    artwork: 'M8 24h32c0 9-7 14-16 14S8 33 8 24Zm11 14v3h10v-3m0-14 4-9c-3-6 1-11 5-9s4 7-1 10l-4 8' },
  { id: 'rolling', label: '翻身', family: 'motion', hue: 177, matches: /翻身|翻滚|翻过身/,
    artwork: 'M39 20a16 16 0 1 0-2 13m-7-13 9 1 2-9M16 28c4 4 12 4 16 0' },
  { id: 'sitting', label: '坐立', family: 'motion', hue: 199, matches: /坐立|坐稳|独坐|坐起来|会坐|学坐|自己坐/,
    artwork: 'M29 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm-7 8-3 10 9 1 7 6m-9-16 6 6h5M8 37h30l3 5H6Z' },
  { id: 'crawling', label: '爬行', family: 'motion', hue: 125, matches: /爬行|匍匐|会爬|学爬|爬来爬去|爬起来|向前爬/,
    artwork: 'M40 16a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM9 35h8l3-9 10-3 5 7v5h6m-21-9-8 2-3 6M6 15h11m-7 5h6' },
  { id: 'standing', label: '站立', family: 'motion', hue: 218, matches: /站立|站稳|站起来|独站|会站|扶站|扶着站/,
    artwork: 'M29 10a5 5 0 1 1-10 0 5 5 0 0 1 10 0Zm-5 9v12m0-11-9 7m9-7 9 7m-9 4-5 9m5-9 5 9M8 41h32' },
  { id: 'walking', label: '走路与第一步', family: 'motion', hue: 258, matches: /走路|第一步|学步|会走|独立行走|迈出.{0,5}步|迈了.{0,5}步/,
    artwork: 'M9 25c0-5 6-8 9-3l3 7c1 4-2 8-6 7-5-1-6-7-6-11Zm18-9c0-5 6-8 9-3l3 7c1 4-2 8-6 7-5-1-6-7-6-11ZM10 15h.1m4-2h.1m15-7h.1m4-2h.1' },
  { id: 'toys', label: '玩具与游戏', family: 'play', hue: 47, matches: /玩具|积木|摇铃|拼图|捉迷藏|躲猫猫|过家家|玩(小车|球)/,
    artwork: 'M7 25h17v16H7Zm18-3 8-13 8 13Zm2 5h14v14H27ZM12 33h7m-3.5-3.5v7' },
  { id: 'first-tooth', label: '长牙', family: 'keepsake', hue: 160, matches: /长牙|出牙|第一颗牙|乳牙|冒牙/,
    artwork: 'M24 11c-9-6-16 1-14 9 1 4 3 6 4 12 2 10 6 7 8 0l2-5 2 5c2 7 6 10 8 0 1-6 3-8 4-12 2-8-5-15-14-9Z' },
  { id: 'first-words', label: '开口说话', family: 'keepsake', hue: 289, matches: /开口|说话|说了第一句|喊(爸爸|妈妈)|叫(爸爸|妈妈)|叫人|咿呀/,
    artwork: 'M8 11h32v22H23l-9 7v-7H8ZM16 22h.1m8 0h.1m8 0h.1' },
  { id: 'bath', label: '洗澡玩水', family: 'routine', hue: 185, matches: /洗澡|泡澡|沐浴|玩水|小浴缸/,
    artwork: 'M6 27h36l-3 8a7 7 0 0 1-7 5H16a7 7 0 0 1-7-5Zm8 13-2 4m22-4 2 4M13 21a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm13-5a5 5 0 1 0 0-10 5 5 0 0 0 0 10Zm10 7a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z' },
  { id: 'sleep', label: '睡觉与午睡', family: 'routine', hue: 240, matches: /睡觉|午睡|小憩|入睡|睡姿|晚安|睡着|睡整觉/,
    artwork: 'M9 30h30v8H9Zm-3-8v19m36-17v17M12 23h10v7m5-13h11l-11 7h11M17 6v9m-4-4h8' },
  { id: 'birthday', label: '生日', family: 'party', hue: 326, matches: /生日|周岁(宴|礼|照|庆|纪念)|满一周岁|抓周|吹蜡烛/,
    artwork: 'M9 29h30v11H9Zm4-9h22v9H13Zm11 0v-7m0-2c-5-3 0-7 0-7s5 4 0 7ZM6 15h6m-3-3v6m27-7h6m-3-3v6' },
  { id: 'crafts', label: '手工与画画', family: 'play', hue: 16, matches: /手工|画画|彩纸|画笔|调色|捏泥|剪纸|涂鸦|颜色画进/,
    artwork: 'M8 33 29 12l7 7-21 21H8Zm16-16 7 7m2-16 3-3 7 7-3 3M7 12h10m-5-5v10m19 20h10m-5-5v10' },
  { id: 'outdoors', label: '户外探索', family: 'play', hue: 101, matches: /户外|郊游|露营|野餐|散步|放风筝|沙滩|去公园/,
    artwork: 'M6 38 18 20l6 9 7-14 11 23ZM34 13a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM9 15h9' },
];

export function inferGrowthPosterTheme(title: string, description: string) {
  return growthPosterThemes.find(theme => theme.matches.test(title))
    ?? growthPosterThemes.find(theme => theme.matches.test(description));
}
