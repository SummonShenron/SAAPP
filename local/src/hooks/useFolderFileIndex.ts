import { useEffect, useState } from 'react';
import { makeFileIndex, type FileIndex } from '../fileLinks';
import type { FolderSource } from '../folderSource';
import { isSecretName } from '../localWorkspace';

// The files of the connected folder, as an index that says which words in a reply are one of them (fileLinks.ts), so a path in Sonic's answer becomes a link that opens it in the file pane. Read again whenever the
// folder is connected, finishes syncing or is edited (`refreshKey`), never on every render; null while there is no folder to read (the browser's own, or one a runner sent: folderSource.ts).
export function useFolderFileIndex(getSource: () => FolderSource | null, refreshKey: string): FileIndex | null {
  const [loaded, setLoaded] = useState<{ key: string; index: FileIndex | null } | null>(null);
  useEffect(() => {
    let live = true;
    const source = getSource();
    if (!source) return undefined;
    // Never asks for permission (that needs a click): a folder that cannot be read now simply links nothing.
    void source.access(false).then(allowed => (allowed ? source.list() : null)).then(
      result => { if (live) setLoaded({ key: refreshKey, index: result ? makeFileIndex(result.files, isSecretName, result.more) : null }); },
      () => { if (live) setLoaded({ key: refreshKey, index: null }); },
    );
    return () => { live = false; };
  }, [getSource, refreshKey]);
  return loaded && loaded.key === refreshKey ? loaded.index : null;
}
