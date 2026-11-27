// Display helper: legacy prepared libraries may carry editorial prefixes in
// labels. Strip them so the UI presents a clean place/month name. The metadata
// itself is kept intact for compatibility with existing indexes and exports.
export function cleanLabel(label: string): string {
  return label
    .replace(/^示例\s*[·・]\s*/, '')
    .replace(/^公开样例\s*[·・]\s*/, '')
    .replace(/^成长样例\s*[·・]\s*/, '')
    .replace(/^公开演示\s*[·・]\s*/, '')
    .replace(/（模拟地点）/g, '')
    .replace(/（不同儿童[^）]*）/g, '')
    .trim();
}
