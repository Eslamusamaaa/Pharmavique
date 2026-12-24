// Builds the website (`dist/`) and makes it installable on a phone's home screen.
//
//   npm run build:web
//
// 1. `expo export -p web` with an empty API address, so the app calls the address it was opened
//    from (the API serves the website itself; see PHARMAVIQUE_WEB_DIR).
// 2. The exported index.html has no manifest, no home-screen icon, an English left-to-right page
//    and a zoomable viewport; this adds what a phone needs. The icons and the manifest are in
//    `public/`, which the export copies into `dist/`.
import { execSync } from 'node:child_process';
import { copyFileSync, existsSync, readdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

execSync('npx expo export -p web --output-dir dist', {
  stdio: 'inherit',
  env: { ...process.env, EXPO_PUBLIC_API_URL: '' },
});

// 3. The export puts the fonts and the images of packages under `dist/assets/node_modules/`. Some
//    hosts (Vercel's Python functions) leave every folder called `node_modules` out of what they
//    serve, so every font answered 404 and the page stayed blank while it waited for them. The
//    folder is renamed and each reference to it is rewritten.
const FROM = 'assets/node_modules/';
const TO = 'assets/vendor/';
if (existsSync('dist/assets/node_modules')) {
  renameSync('dist/assets/node_modules', 'dist/assets/vendor');
  let rewritten = 0;
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) walk(path);
      else if (/\.(js|json|html|css|map)$/.test(entry.name)) {
        const text = readFileSync(path, 'utf8');
        if (text.includes(FROM)) {
          writeFileSync(path, text.split(FROM).join(TO));
          rewritten += 1;
        }
      }
    }
  };
  walk('dist');
  console.log(`dist/assets/node_modules renamed to dist/assets/vendor (${rewritten} files rewritten)`);
}

// 4. The box camera reads barcodes with a wasm file that its package fetches from a public CDN. It
//    is served from here instead: nothing about the visitor goes to a third party.
copyFileSync('node_modules/zxing-wasm/dist/reader/zxing_reader.wasm', 'dist/zxing_reader.wasm');

const HEAD = `
    <meta name="theme-color" content="#F5F9F8" />
    <meta name="color-scheme" content="light" />
    <meta name="mobile-web-app-capable" content="yes" />
    <meta name="apple-mobile-web-app-capable" content="yes" />
    <meta name="apple-mobile-web-app-status-bar-style" content="default" />
    <meta name="apple-mobile-web-app-title" content="Pharmavique" />
    <meta name="format-detection" content="telephone=no" />
    <meta name="description" content="معلومات الأدوية من سجل هيئة الغذاء والدواء. للاطلاع فقط وليست نصيحة طبية." />
    <link rel="manifest" href="/manifest.webmanifest" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
    <link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png" />
    <style id="pharmavique-page">
      html, body { background: #F5F9F8; overscroll-behavior: none; -webkit-text-size-adjust: 100%; }
    </style>
`;

const file = 'dist/index.html';
let html = readFileSync(file, 'utf8');
// Arabic, but no `dir="rtl"`: the screens lay themselves out right to left (rows are `row-reverse`,
// text is right-aligned with `writingDirection: 'rtl'`), exactly as on a phone, and every text gets
// `dir="auto"` from react-native-web. A right-to-left page mirrored every row back: the home tab,
// the back arrow and the main button ended up on the left.
html = html.replace('<html lang="en">', '<html lang="ar">');
html = html.replace(
  /<meta name="viewport"[^>]*>/,
  // No `viewport-fit=cover`: with it the page is drawn under the status bar, and on a phone's home
  // screen iOS blurs that strip over the logo and the role button. Without it the page starts below
  // the status bar, which is filled with the page colour.
  '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1" />',
);
html = html.replace('</head>', `${HEAD}  </head>`);
if (!html.includes('rel="manifest"') || !html.includes('<html lang="ar">')) {
  throw new Error('index.html was not patched: the export format changed');
}
writeFileSync(file, html);
console.log('dist/index.html patched for the home screen');
