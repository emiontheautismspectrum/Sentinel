export const mean = (a: number[]) => a.reduce((s, x) => s + x, 0) / a.length;
export const std = (a: number[]) => { if (a.length < 2) return 0; const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); };
export const median = (a: number[]) => { if (!a.length) return 0; const s = [...a].sort((x, y) => x - y), h = Math.floor(s.length / 2); return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
export const clip = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
