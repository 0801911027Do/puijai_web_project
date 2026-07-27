const path = require('path');
const fs = require('fs');
const { spawnSync } = require('child_process');

const projectRoot = path.resolve(__dirname, '..');
process.chdir(projectRoot);

function findChromeExecutable() {
  const platform = process.platform;
  const paths = {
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

  for (const candidate of paths[platform] || []) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }

  return undefined;
}

function escapeArg(arg) {
  if (process.platform === 'win32') {
    return arg.replace(/"/g, '\\"');
  }
  return arg;
}

function runCommand(command, args, options = {}) {
  const env = options.env || process.env;
  const result = spawnSync(command, args, {
    stdio: options.stdio || 'pipe',
    env,
    encoding: 'utf8',
  });

  if (result.error) {
    throw result.error;
  }

  if (result.status !== 0) {
    const errorMessage = `Command failed: ${command} ${args.join(' ')}\n${result.stderr || ''}`;
    throw new Error(errorMessage);
  }

  return result;
}

function resolveBinary(name) {
  const packageRoot = path.dirname(require.resolve(`${name}/package.json`));
  if (name === 'tailwindcss') {
    return path.resolve(packageRoot, 'lib', 'cli.js');
  }
  if (name === 'critical') {
    return path.resolve(packageRoot, 'cli.js');
  }
  return path.resolve(projectRoot, 'node_modules', '.bin', name);
}

function main() {
  const env = { ...process.env };
  env.PUPPETEER_EXECUTABLE_PATH =
    env.PUPPETEER_EXECUTABLE_PATH || env.CHROME_PATH || findChromeExecutable();
  env.PUPPETEER_SKIP_DOWNLOAD = '1';

  if (!env.PUPPETEER_EXECUTABLE_PATH) {
    console.warn('Warning: No Chrome executable was detected automatically.');
    console.warn('Set PUPPETEER_EXECUTABLE_PATH or CHROME_PATH if the build fails.');
  }

  const tailwindCli = resolveBinary('tailwindcss');
  const criticalCli = resolveBinary('critical');

  console.log('Building Tailwind CSS...');
  runCommand(process.execPath, [tailwindCli, '-i', './tailwind-input.css', '-o', './static/dist/tailwind.css', '--minify'], {
    env,
    stdio: 'inherit',
  });

  console.log('Extracting critical CSS...');
  const critical = runCommand(
    process.execPath,
    [
      criticalCli,
      'templates/dashboard.html',
      '--base',
      './',
      '--css',
      './static/dist/tailwind.css',
      '--width',
      '1300',
      '--height',
      '900',
      '--extract',
    ],
    { env },
  );

  const outputPath = path.resolve(projectRoot, 'static', 'dist', 'critical.css');
  fs.writeFileSync(outputPath, critical.stdout || '');
  console.log(`Critical CSS written to ${outputPath}`);
}

main();
