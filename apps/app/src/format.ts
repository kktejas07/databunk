export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024, i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}
export const count = (n: number) => n.toLocaleString('en-US');
const NAMES: Record<string, string> = { google_drive: 'Google Drive', onedrive: 'OneDrive', dropbox: 'Dropbox', s3: 'Amazon S3', sftp: 'SFTP server', webdav: 'WebDAV' };
export const providerName = (p: string) => NAMES[p] ?? p;
