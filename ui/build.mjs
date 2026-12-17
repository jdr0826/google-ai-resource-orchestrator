import { build } from 'esbuild';
import { readFileSync, writeFileSync, statSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const templatePath = resolve(__dirname, 'src/template.html');
const cssPath = resolve(__dirname, 'src/styles.css');
const entryPath = resolve(__dirname, 'src/app.ts');
const outPath = resolve(__dirname, 'dashboard.html');

async function main() {
  const result = await build({
    entryPoints: [entryPath],
    bundle: true,
    format: 'iife',
    platform: 'browser',
    target: ['es2020'],
    minify: true,
    write: false,
    logLevel: 'info',
  });

  if (!result.outputFiles || result.outputFiles.length === 0) {
    throw new Error('esbuild produced no output');
  }

  const jsCode = result.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');
  const cssCode = readFileSync(cssPath, 'utf8');
  const template = readFileSync(templatePath, 'utf8');

  const html = template
    .replace('/*__INLINE_CSS__*/', () => cssCode)
    .replace('/*__INLINE_JS__*/', () => jsCode);

  // Strict CSP sanity checks: zero external CDN scripts, stylesheets, or font imports
  const forbiddenPatterns = [
    /<script[^>]+src\s*=\s*["']https?:/i,
    /<link[^>]+href\s*=\s*["']https?:/i,
    /@import\s+url\s*\(\s*["']?https?:/i,
  ];
  for (const re of forbiddenPatterns) {
    if (re.test(html)) {
      throw new Error(`CSP violation detected in bundled dashboard.html: ${re}`);
    }
  }

  writeFileSync(outPath, html, 'utf8');
  const sizeBytes = statSync(outPath).size;
  const maxBytes = 10 * 1024 * 1024;
  if (sizeBytes === 0 || sizeBytes >= maxBytes) {
    throw new Error(`Invalid output size: ${sizeBytes} bytes`);
  }

  console.log(
    `[OK] Bundled single-file MCP App: ${outPath} (${(sizeBytes / 1024).toFixed(1)} KiB, zero external CDN URLs)`
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
