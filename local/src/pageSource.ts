import { listRunnerFolderFiles, readRunnerFolderFile } from './api';
import { browserSource, serverSource, type FolderSource } from './folderSource';
import { fileStamp } from './localEdits';
import { hasReadPermission, isSecretName, type FsDirectoryHandle } from './localWorkspace';

// The real folder sources the page hands the file pane (folderSource.ts holds the logic and is tested without a browser; this file only plugs in the browser's own pieces).

const runnerFolder = serverSource({ files: listRunnerFolderFiles, file: readRunnerFolderFile }, isSecretName);

/** The folder a runner sent, read back from the server's copy. */
export function runnerFolderSource(): FolderSource {
  return runnerFolder;
}

/** A folder the person opened in this browser, read from their own disk. */
export function browserFolderSource(handle: FsDirectoryHandle): FolderSource {
  return browserSource(handle, { isSecret: isSecretName, hasAccess: hasReadPermission, stamp: fileStamp });
}
