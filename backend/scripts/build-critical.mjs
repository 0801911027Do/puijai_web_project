import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { spawnSync } from 'child_process';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
process.chdir(projectRoot);

function findChromeExecutable() {
  const platform = process.platform;
  const candidates = {
    win32: [
      'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files\\Chromium\\Application\\chrome.exe',
    ],
    darwin: [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
    ],
    linux: [
      '/usr/bin/google-chrome-stable',
      '/usr/bin/google-chrome',
      '/usr/bin/chromium-browser',
      '/usr/bin/chromium',
    ],
  };

  for (const candidate of candidates[platform] || []) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }

  return undefined;
}

function runCommand(command, args, env) {
  const result = spawnSync(process.execPath, [command, ...args], {
    stdio: 'inherit',
    env,
    cwd: projectRoot,
  });

  if (result.error) {
    throw result.error;
  }

  if (result.status !== 0) {
    throw new Error(`Command failed: ${process.execPath} ${command} ${args.join(' ')}`);
  }

  return result;
}

async function main() {
  const chromePath =
    process.env.PUPPETEER_EXECUTABLE_PATH ||
    process.env.CHROME_PATH ||
    findChromeExecutable();

  if (chromePath) {
    process.env.PUPPETEER_EXECUTABLE_PATH = chromePath;
  } else {
    console.warn('Warning: No Chrome executable detected.');
    console.warn('Set PUPPETEER_EXECUTABLE_PATH or CHROME_PATH if the build fails.');
  }
  process.env.PUPPETEER_SKIP_DOWNLOAD = '1';

  const tailwindCli = path.resolve(projectRoot, 'node_modules', 'tailwindcss', 'lib', 'cli.js');

  console.log('Building Tailwind CSS...');
  runCommand(tailwindCli, ['-i', './tailwind-input.css', '-o', './static/dist/tailwind.css', '--minify'], process.env);

  console.log('Extracting critical CSS...');
  const { generate } = await import('critical');

  if (!process.env.PUPPETEER_EXECUTABLE_PATH) {
    throw new Error('Could not locate Chrome. Set PUPPETEER_EXECUTABLE_PATH or CHROME_PATH to a browser executable.');
  }

  await generate({
    src: 'templates/dashboard.html',
    base: './',
    css: './static/dist/tailwind.css',
    width: 1300,
    height: 900,
    extract: true,
    target: './static/dist/critical.css',
  });

  console.log('Critical CSS written to ./static/dist/critical.css');
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
