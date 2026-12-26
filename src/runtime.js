// Language-neutral runtime. All translated content comes from a language pack.
const config = __LOCALE_CONFIG__;
const dictionary = config.dictionary;
const preserve = new Set(config.preserve);
const rules = config.rules.map(rule => [new RegExp(rule.pattern, rule.flags || ''), rule.replacement]);
const shortcutWords = ['Settings', 'Quit Game', 'Rhythm Game', 'Story Mode', 'Wallpaper Change',
  'Song Select', 'Pause', 'Retry', 'Up', 'Down', 'Purchase'];
const shortcutPattern = new RegExp('\\b(' + shortcutWords.join('|') + ')\\b', 'g');
function translate(value) {
  if (typeof value !== 'string' || !value || preserve.has(value)) return value;
  if (Object.hasOwn(dictionary, value)) return dictionary[value];
  const key = value.trim();
  if (preserve.has(key)) return value;
  if (Object.hasOwn(dictionary, key)) return value.replace(key, () => dictionary[key]);
  for (const [pattern, replacement] of rules) {
    if (pattern.test(value)) return value.replace(pattern, replacement);
  }
  if (value.includes(':') || value.includes('=')) return value.replace(shortcutPattern, word => dictionary[word] || word);
  if (globalThis.__ndnxL10n?.trace && /[A-Za-z]{3}/.test(value)) globalThis.__ndnxL10n.missing.add(value);
  return value;
}
globalThis.__ndnxL10n = {
  version: '0.3.0', locale: config.code, dictionary, translate, glyphs: config.glyphs,
  nativeGameLocale: config.nativeGameLocale, nativeOverrides: config.nativeOverrides,
  trace: false, missing: new Set(),
  fontFamily(value) {
    if (!config.font) return value;
    const families = Array.isArray(value) ? [...value] : String(value).split(',');
    if (!families.some(v => v.includes(config.font.family))) families.unshift(config.font.family);
    return families;
  }
};
if (config.font) {
  const face = new FontFace(config.font.family, `url(${config.font.url})`);
  document.fonts.add(await face.load());
}
document.documentElement.lang = config.code;
