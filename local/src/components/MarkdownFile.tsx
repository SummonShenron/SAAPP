import React, { Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { slugOf } from '../folderFiles';

// A markdown file from the connected folder, drawn for reading (components/FileReader.tsx). The same Markdown engine as the chat replies, with what a document needs: anchors on its headings,
// links to its sibling files that open in the reader, pictures from the folder, tables that scroll, and highlighted code.
//
// WHAT A DOCUMENT CANNOT DO. It is someone's writing, so: raw HTML in it is never drawn (no rehype-raw: it shows as nothing, not as markup); a link to the internet opens in a new tab with no
// opener; a picture from the internet is never loaded (loading one tells its server that this file was opened); a link to a file in the folder is checked by `resolve` first (inside the folder,
// not hidden, not secret) and a link that fails is plain text. Nothing here fetches anything but through `loadImage`.

const HighlightedCode = lazy(() => import('./HighlightedCode'));

/** A code block, highlighted (the highlighter is loaded the first time one is shown). */
export function CodeView({ language, code }: { language: string; code: string }) {
  return (
    <Suspense fallback={<pre className="fr-plain">{code}</pre>}>
      <HighlightedCode language={language} code={code} />
    </Suspense>
  );
}

function decoded(text: string): string {
  try { return decodeURIComponent(text); } catch { return text; }      // a link such as #100% is not valid to decode
}

function textOf(node: React.ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) return textOf(node.props.children);
  return '';
}

/** A picture from the folder. A reference that is not a file in the folder (above all, one from the internet) is shown as its description, with nothing loaded. */
function FolderImage({ src, alt, resolve, loadImage }: { src: string; alt: string; resolve: (ref: string) => string | null; loadImage: (path: string) => Promise<string | null> }) {
  const path = useMemo(() => resolve(src), [resolve, src]);
  // What came back, and for which path: a result for another path (this component was given a new one) is ignored, so nothing is set while the effect starts.
  const [result, setResult] = useState<{ path: string; url: string | null } | null>(null);
  useEffect(() => {
    let live = true;
    let made: string | null = null;
    if (!path) return undefined;
    void loadImage(path).then(address => {
      if (!live) { if (address) URL.revokeObjectURL(address); return; }
      made = address;
      setResult({ path, url: address });
    }, () => { if (live) setResult({ path, url: null }); });
    // The address is revoked here, so the result holding it goes too: nothing may draw a picture from an address that no longer works.
    return () => { live = false; if (made) { URL.revokeObjectURL(made); setResult(null); } };
  }, [path, loadImage]);
  const mine = result && result.path === path ? result : null;
  if (mine?.url) return <img className="fr-img" src={mine.url} alt={alt} />;
  const why = !path ? 'Pictures from the internet are not loaded here, so opening this file tells no one.' : mine ? 'That picture could not be read from the folder.' : 'Loading the picture...';
  return <span className="fr-noimg" title={why}>[picture{alt ? `: ${alt}` : ''}]</span>;
}

interface Props {
  /** The document, without its front matter. */
  text: string;
  /** Looks a reference up in the folder: the path it means, or null when it may not be opened. */
  resolve: (ref: string) => string | null;
  openPath: (path: string) => void;
  loadImage: (path: string) => Promise<string | null>;
}

export default function MarkdownFile({ text, resolve, openPath, loadImage }: Props) {
  const root = useRef<HTMLDivElement>(null);

  const components = useMemo(() => {
    const jump = (id: string) => {
      const target = root.current?.querySelector(`#${CSS.escape(`fr-${id}`)}`);
      if (target) target.scrollIntoView({ block: 'start' });
    };
    const heading = (Tag: 'h1' | 'h2' | 'h3' | 'h4' | 'h5' | 'h6') => function Heading({ children }: { children?: React.ReactNode }) {
      return <Tag id={`fr-${slugOf(textOf(children))}`}>{children}</Tag>;
    };
    return {
      h1: heading('h1'), h2: heading('h2'), h3: heading('h3'), h4: heading('h4'), h5: heading('h5'), h6: heading('h6'),
      a: ({ href, children }: React.ComponentPropsWithoutRef<'a'> & { node?: unknown }) => {
        const ref = href ?? '';
        if (ref.startsWith('#')) return <a href={ref} onClick={event => { event.preventDefault(); jump(slugOf(decoded(ref.slice(1)))); }}>{children}</a>;
        if (/^(https?:|mailto:)/i.test(ref)) return <a href={ref} target="_blank" rel="noopener noreferrer">{children}</a>;
        const path = ref ? resolve(ref) : null;
        if (path) return <a href={ref} onClick={event => { event.preventDefault(); openPath(path); }}>{children}</a>;
        return <span className="fr-deadlink" title="That is not a file in the folder that can be opened here.">{children}</span>;
      },
      img: ({ src, alt }: React.ComponentPropsWithoutRef<'img'> & { node?: unknown }) => <FolderImage src={typeof src === 'string' ? src : ''} alt={alt ?? ''} resolve={resolve} loadImage={loadImage} />,
      // `pre` appears only for a fenced block (see components/MessageMarkdown.tsx), so it does the block/inline split.
      pre: ({ children }: { children?: React.ReactNode }) => {
        const code = children as { props?: { className?: string; children?: React.ReactNode } };
        const language = /language-([\w-]+)/.exec(code?.props?.className ?? '')?.[1] ?? 'text';
        return <CodeView language={language} code={String(code?.props?.children ?? '').replace(/\n$/, '')} />;
      },
      code: ({ children, ...rest }: React.ComponentPropsWithoutRef<'code'> & { node?: unknown }) => {
        const clean: Record<string, unknown> = { ...rest };
        delete clean.node;
        return <code {...clean} className="fr-code">{children}</code>;
      },
      table: ({ children }: { children?: React.ReactNode }) => <div className="fr-table"><table>{children}</table></div>,
    };
  }, [resolve, openPath, loadImage]);

  return (
    <div className="fr-md" ref={root}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{text}</ReactMarkdown>
    </div>
  );
}
