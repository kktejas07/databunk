import { Platform } from 'react-native';
import * as DocumentPicker from 'expo-document-picker';
import { File as NativeFile } from 'expo-file-system';
import { sha256 } from '@noble/hashes/sha2.js';

/** One file on this phone or computer, read a piece at a time so a large file never has to fit in memory. */
export type LocalFile = {
  path: string;
  size: number;
  mime: string | null;
  modifiedAt: string | null;
  read: (offset: number, length: number) => Promise<Uint8Array>;
  close: () => void;
};

const iso = (ms?: number | null) => (ms ? new Date(ms).toISOString() : null);

function fromWebFile(f: File, path: string): LocalFile {
  return {
    path, size: f.size, mime: f.type || null, modifiedAt: iso(f.lastModified),
    read: async (offset, length) => new Uint8Array(await f.slice(offset, offset + length).arrayBuffer()),
    close: () => {},
  };
}

function fromNativeUri(uri: string, path: string, size: number, mime: string | null, modified: number | null): LocalFile {
  let handle: ReturnType<NativeFile['open']> | null = null;
  return {
    path, size, mime, modifiedAt: iso(modified),
    read: async (offset, length) => {
      handle ??= new NativeFile(uri).open();
      handle.offset = offset;
      return handle.readBytes(length);
    },
    close: () => { try { handle?.close(); } catch { /* already closed */ } handle = null; },
  };
}

/** Files that share a name get a number in front, so two "IMG_1.jpg" from different folders do not overwrite each other. */
function uniquePaths(files: LocalFile[]): LocalFile[] {
  const seen = new Map<string, number>();
  return files.map((f) => {
    const n = (seen.get(f.path) ?? 0) + 1;
    seen.set(f.path, n);
    return n === 1 ? f : { ...f, path: `${n}-${f.path}` };
  });
}

/** Opens the system file picker. On the web a whole folder can be chosen. On phones the picker takes several files at once. */
export async function pickFiles(folder: boolean): Promise<LocalFile[]> {
  if (Platform.OS === 'web') {
    const picked = await new Promise<File[]>((resolve) => {
      const input = document.createElement('input');
      input.type = 'file';
      input.multiple = true;
      if (folder) input.setAttribute('webkitdirectory', '');
      input.onchange = () => resolve(Array.from(input.files ?? []));
      input.oncancel = () => resolve([]);
      input.click();
    });
    return uniquePaths(picked.map((f) => fromWebFile(f, (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name)));
  }
  const r = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
  if (r.canceled) return [];
  return uniquePaths(r.assets.map((a) => fromNativeUri(a.uri, a.name, a.size ?? new NativeFile(a.uri).size ?? 0, a.mimeType ?? null, a.lastModified ?? null)));
}

export const HASH_PIECE = 4 * 1024 * 1024;

/** SHA-256 of the whole file, made a piece at a time before anything is sent. */
export async function hashFile(f: LocalFile, onPiece?: (bytes: number) => void): Promise<string> {
  const h = sha256.create();
  for (let off = 0; off < f.size; off += HASH_PIECE) {
    const piece = await f.read(off, Math.min(HASH_PIECE, f.size - off));
    h.update(piece);
    onPiece?.(piece.length);
  }
  return Array.from(h.digest(), (b) => b.toString(16).padStart(2, '0')).join('');
}
