// Writes dist/privacy.html and dist/terms.html. They are published only when the name of whoever runs Databunk and a working
// contact address are set (EXPO_PUBLIC_LEGAL_NAME, EXPO_PUBLIC_LEGAL_CONTACT), so an unfinished policy never goes live.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';

const name = process.env.EXPO_PUBLIC_LEGAL_NAME?.trim();
const contact = process.env.EXPO_PUBLIC_LEGAL_CONTACT?.trim();
if (!name || !contact) {
  console.log('Privacy and terms pages: not published (EXPO_PUBLIC_LEGAL_NAME and EXPO_PUBLIC_LEGAL_CONTACT are not set)');
  process.exit(0);
}
const escape = (s) => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
const page = (title, body) => `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title} · Databunk</title>
<style>
body{font:17px/1.65 system-ui,sans-serif;max-width:44rem;margin:0 auto;padding:2rem 1.25rem 5rem;color:#1c1f33;background:#fff}
h1{font-size:2rem;line-height:1.2;margin:2rem 0 .25rem}h2{font-size:1.3rem;margin:2.5rem 0 .5rem}h3{font-size:1.05rem;margin:1.5rem 0 .25rem}
a{color:#3b4bdb}.date{color:#5b6078;margin-top:0}li{margin:.35rem 0}
table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:.6rem .75rem .6rem 0;border-bottom:1px solid #dcdfea}
code{font-size:.9em}
</style></head><body><nav><a href="/">Databunk</a> · <a href="/privacy">Privacy</a> · <a href="/terms">Terms</a></nav>
<main>${body}</main></body></html>
`;
mkdirSync('dist', { recursive: true });
for (const [file, title] of [['privacy', 'Privacy policy'], ['terms', 'Terms of use']]) {
  const body = readFileSync(new URL(`./${file}.html`, import.meta.url), 'utf8')
    .replaceAll('{{NAME}}', () => escape(name)).replaceAll('{{CONTACT}}', () => escape(contact));
  writeFileSync(`dist/${file}.html`, page(title, body));
}
console.log('Privacy and terms pages: published');
