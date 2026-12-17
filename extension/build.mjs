// Đóng gói extension vào dist/ (load unpacked từ thư mục này)
import { build } from 'esbuild'
import { cpSync, mkdirSync, rmSync } from 'node:fs'

rmSync('dist', { recursive: true, force: true })
mkdirSync('dist')
const common = { bundle: true, target: 'chrome120', logLevel: 'info' }
await build({ ...common, entryPoints: ['src/background.ts'], outfile: 'dist/background.js', format: 'esm' })
for (const [entry, out] of [
  ['src/content/observer.main.ts', 'observer.main.js'],
  ['src/content/relay.ts', 'relay.js'],
  ['src/ui/options.ts', 'options.js'],
  ['src/ui/popup.ts', 'popup.js'],
]) {
  await build({ ...common, entryPoints: [entry], outfile: `dist/${out}`, format: 'iife' })
}
cpSync('manifest.json', 'dist/manifest.json')
cpSync('src/ui/options.html', 'dist/options.html')
cpSync('src/ui/popup.html', 'dist/popup.html')
