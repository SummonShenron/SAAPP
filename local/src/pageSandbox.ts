// How a page (HTML or SVG) that a model or a file wrote is shown in the app without being able to touch the app (components/PagePanel.tsx).
//
// A page is never put into the app's own document. It is shown in a frame inside a frame:
//   outer frame  sandboxed, holds a wrapper that sets the content policy (nothing from the network, no forms, no frames);
//   inner frame  sandboxed, holds the page, and inherits that policy.
// Neither frame is ever given allow-same-origin, so the page has no origin: the app's document, cookies and storage are out of its reach.
//
// Two ways to show it:
//   preview  scripts off, and the source is cleaned first. Nothing it is written to do can send anything anywhere. Every page opens this way.
//   run      scripts on, only when the person presses Run. It still cannot reach the app or the account, and the policy stops ordinary requests,
//            but a browser still lets a hostile page signal out (a prerender link, WebRTC, the bare connection a blocked navigation opens), so what is
//            written inside the page could leave the machine. The panel says so beside the button.

export type PageMode = 'preview' | 'run';
export type PageKind = 'html' | 'svg';

const COMMON = "default-src 'none'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; form-action 'none'; base-uri 'none'";
export const POLICY: Record<PageMode, string> = {
  preview: COMMON,
  run: `${COMMON}; script-src 'unsafe-inline' 'unsafe-eval'`,
};
/** The sandbox of BOTH frames. Never add allow-same-origin: with allow-scripts it would hand the page the app itself. */
export const SANDBOX: Record<PageMode, string> = { preview: '', run: 'allow-scripts' };

export function escapeSrcdoc(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/"/g, '&quot;');
}

/** The wrapper document for the outer frame: the policy, then the inner frame holding `page`. */
export function frameDocument(page: string, mode: PageMode, scheme: 'light' | 'dark'): string {
  return '<!doctype html><meta charset="utf-8">'
    + `<meta http-equiv="Content-Security-Policy" content="${POLICY[mode]}">`
    + `<style>:root{color-scheme:${scheme}}html,body{margin:0;padding:0;height:100%;overflow:hidden}iframe{display:block;border:0;width:100%;height:100%;color-scheme:${scheme}}</style>`
    + `<iframe title="Page" sandbox="${SANDBOX[mode]}" srcdoc="${escapeSrcdoc(page)}"></iframe>`;
}

// --- reading what a block of code is ---

const LEADING_COMMENTS = /^\s*(?:<\?xml[\s\S]*?\?>\s*)?(?:<!--[\s\S]*?-->\s*)*/;

function afterComments(code: string): string {
  return code.replace(LEADING_COMMENTS, '');
}

/** What a fenced block can be opened as, or null when it is not a page. */
export function pageKind(language: string, code: string): PageKind | null {
  const lang = language.toLowerCase();
  const start = afterComments(code);
  if (/^(<!doctype\s+svg[^>]*>\s*)?<svg[\s>]/i.test(start)) return ['svg', 'xml', 'html', 'text'].includes(lang) ? 'svg' : null;
  if (lang === 'html' || lang === 'htm') return /<[a-z!]/i.test(code) ? 'html' : null;
  if (lang === 'text' && /^<(!doctype\s+html|html[\s>])/i.test(start)) return 'html';
  return null;
}

/** A page that stands on its own, so it is worth opening without being asked: a whole document (or drawing) that brings its own look and needs no other file. */
export function isSelfContainedPage(language: string, code: string): boolean {
  const kind = pageKind(language, code);
  if (kind === 'svg') return /<\/svg>\s*$/i.test(code.trim()) && code.length > 300;
  if (kind !== 'html') return false;
  if (!/^<(!doctype\s+html|html[\s>])/i.test(afterComments(code)) || !/<\/html>\s*$/i.test(code.trim())) return false;
  if (!/<(style|svg|canvas)[\s>]/i.test(code)) return false;
  // A script from a file beside it (or a module entry point) is a project's own file, not a finished page.
  return !/<script\b[^>]*\bsrc\s*=/i.test(code);
}

/** The first self-contained page among the fenced blocks of a reply, or null. */
export function firstPageIn(markdown: string): { kind: PageKind; source: string; title: string } | null {
  const fence = /^( {0,3})(`{3,}|~{3,})[ \t]*([\w+-]*)[^\n]*\n([\s\S]*?)\n {0,3}\2[`~]*[ \t]*$/gm;
  for (const match of markdown.matchAll(fence)) {
    const language = match[3] || 'text';
    const source = match[4];
    if (isSelfContainedPage(language, source)) return { kind: pageKind(language, source) as PageKind, source, title: pageTitle(source) };
  }
  return null;
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };

export function pageTitle(source: string, fallback = 'Page'): string {
  const found = /<title[^>]*>([\s\S]*?)<\/title>/i.exec(source) ?? /<h1[^>]*>([\s\S]*?)<\/h1>/i.exec(source);
  const text = (found?.[1] ?? '')
    .replace(/<[^>]*>/g, '')
    .replace(/&(amp|lt|gt|quot|apos|nbsp);/g, (_, name: string) => ENTITIES[name])
    .replace(/\s+/g, ' ')
    .trim();
  return text ? text.slice(0, 80) : fallback;
}

export function downloadName(title: string, kind: PageKind): string {
  const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50);
  return `${slug || 'page'}.${kind}`;
}

/** Whether there is anything for Run to turn on. */
export function hasScripts(source: string): boolean {
  return /<script\b/i.test(source) || /<[a-z][^>]*\son[a-z]+\s*=/i.test(source) || /\bhref\s*=\s*["']?\s*javascript:/i.test(source);
}

/** Whether the page asks for files from the internet, which the policy blocks (so the person is told why parts may be missing). */
export function asksForOutside(source: string): boolean {
  return /<(?:script|img|iframe|video|audio|source|embed)\b[^>]*\bsrc\s*=\s*["']?\s*(?:https?:)?\/\//i.test(source)
    || /<link\b(?=[^>]*\brel\s*=\s*["']?stylesheet)[^>]*\bhref\s*=\s*["']?\s*(?:https?:)?\/\//i.test(source)
    || /@import\s+(?:url\()?\s*["']?\s*(?:https?:)?\/\//i.test(source)
    || /url\(\s*["']?\s*(?:https?:)?\/\//i.test(source)
    || /\b(?:from|import)\s*\(?\s*["']https?:\/\//.test(source);
}

// --- building the page that goes into the inner frame ---

const SVG_PAGE_STYLE = '<style>html,body{margin:0;padding:0}svg{display:block;margin:auto;max-width:100%;height:auto}</style>';

function asDocument(source: string, kind: PageKind): string {
  return kind === 'svg' ? `<!doctype html><meta charset="utf-8">${SVG_PAGE_STYLE}${afterComments(source)}` : source;
}

// Run mode only. A frame with no origin throws on localStorage, which would stop a page's script at its first line, so it gets one that lasts as long as the page is open. And a link to a
// part of the same page ("#totals") would, in a frame like this, load the APP's address instead (blocked, leaving an error page), so it scrolls instead.
const RUN_SHIM = '<script>(()=>{'
  + 'const make=()=>{const m=new Map();return{getItem:(k)=>m.has(String(k))?m.get(String(k)):null,setItem:(k,v)=>{m.set(String(k),String(v))},removeItem:(k)=>{m.delete(String(k))},clear:()=>m.clear(),key:(i)=>[...m.keys()][i]??null,get length(){return m.size}}};'
  + "for(const n of ['localStorage','sessionStorage']){try{void window[n].length}catch(e){try{Object.defineProperty(window,n,{configurable:true,value:make()})}catch(_){}}}"
  + "addEventListener('click',(e)=>{const a=e.target&&e.target.closest&&e.target.closest('a[href^=\"#\"]');if(!a)return;e.preventDefault();let id=a.getAttribute('href').slice(1);try{id=decodeURIComponent(id)}catch(_){}"
  + "const el=id?document.getElementById(id):document.documentElement;if(el)el.scrollIntoView()},true);"
  + '})()</script>';

/** The page with scripts on: the source as written, with the two helpers above put in front of its own scripts (after the doctype, which must stay first). */
export function runPage(source: string, kind: PageKind): string {
  const page = asDocument(source, kind);
  const head = /^\s*(?:<!--[\s\S]*?-->\s*)*<!doctype[^>]*>/i.exec(page);
  return head ? head[0] + RUN_SHIM + page.slice(head[0].length) : `<!doctype html>${RUN_SHIM}${page}`;
}

/** Renames any tag that could ask the network for something, wherever it survived the cleaning (inside a style element's text, say, where a re-read of the page could turn it back into a tag). */
export function defuseTags(html: string): string {
  return html
    .replace(/<(\/?)(link|base)(?![\w-])/gi, '<$1x-$2')
    .replace(/<meta(?![\w-])(?=[^>]*http-equiv)/gi, '<x-meta');
}

const REMOVED = 'script,link,meta[http-equiv],base,iframe,frame,object,embed,portal,template';

/**
 * The page with scripts off, with everything that could fetch or navigate taken out: the frames' sandbox stops scripts, and this stops what a browser does without one (prerender and
 * prefetch links, refreshes, links and forms someone might click). Needs a browser (DOMParser).
 */
export function previewPage(source: string, kind: PageKind): string {
  const doc = new DOMParser().parseFromString(asDocument(source, kind), 'text/html');
  // template: one can carry a whole shadow tree that this walk would not see and the frame would build.
  doc.querySelectorAll(REMOVED).forEach((el) => el.remove());
  doc.querySelectorAll('*').forEach((el) => {
    const tag = el.localName.toLowerCase();
    if (/^(set|animate|animatetransform|animatemotion)$/.test(tag) && /href/i.test(el.getAttribute('attributeName') ?? '')) {
      el.remove();      // an animation can put back the address that is removed below, with no script
      return;
    }
    el.removeAttribute('ping');
    el.removeAttribute('action');
    el.removeAttribute('formaction');
    for (const name of ['href', 'xlink:href']) {
      const value = el.getAttribute(name);
      if (value === null) continue;
      // A link keeps no address at all. Anything else keeps what points inside the page (a gradient, a symbol) or carries its own data (an embedded picture).
      const inside = value.startsWith('#') || value.startsWith('data:');
      if (tag === 'a' || tag === 'area' || !inside) el.removeAttribute(name);
    }
  });
  return `<!doctype html>${defuseTags(doc.documentElement.outerHTML)}`;
}
