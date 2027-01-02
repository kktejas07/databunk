/** Files that share a name get a number in front, so two "IMG_1.jpg" from different folders do not overwrite each other.
 * A number is skipped when another picked file really has that name: "a.txt", "a.txt" and "2-a.txt" keep three names. */
export function uniquePaths<T extends { path: string }>(files: T[]): T[] {
  const taken = new Set(files.map((f) => f.path));
  const seen = new Set<string>();
  const last = new Map<string, number>();
  return files.map((f) => {
    if (!seen.has(f.path)) { seen.add(f.path); return f; }
    let n = (last.get(f.path) ?? 1) + 1;
    while (taken.has(`${n}-${f.path}`)) n++;
    last.set(f.path, n);
    const path = `${n}-${f.path}`;
    taken.add(path);
    return { ...f, path };
  });
}
