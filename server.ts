/**
 * server.ts
 * Production & preview Express server for GraminSMS Quiz.
 * - Listens immediately on process.env.PORT (or 3000) so Cloud Run health checks succeed.
 * - Uses the Python backend bridge when python3 is installed and dev_bridge.py is ready.
 * - Automatically falls back to the built-in Node.js SQLite backend (`server-fallback.ts`)
 *   whenever python3 is unavailable (e.g., Cloud Run Node.js runtime containers).
 * - Uses strictly erasable TypeScript syntax so `node server.ts` runs directly in Node 22+.
 */

import express from 'express';
import {spawn, type ChildProcess} from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createNodeFallbackRouter} from './server-fallback.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

function resolveFrontendDir(): string {
  const candidates = [
    path.join(__dirname, 'feature-phone-quiz', 'frontend'),
    path.join(__dirname, 'dist', 'frontend'),
    path.join(__dirname, 'dist'),
  ];
  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, 'teacher.html')) && fs.existsSync(path.join(dir, 'index.html'))) {
      return dir;
    }
  }
  return candidates[0];
}

const FRONTEND_DIR = resolveFrontendDir();
const BRIDGE_SCRIPT = path.join(__dirname, 'feature-phone-quiz', 'backend', 'dev_bridge.py');
const PORT = Number(process.env.PORT || 3000);

type BackendMode =
  | {kind: 'python'; port: number; proc: ChildProcess}
  | {kind: 'node'; router: express.Router};

function tryStartPythonBridge(timeoutMs = 5000): Promise<{port: number; proc: ChildProcess} | null> {
  if (process.env.FORCE_NODE_BACKEND === '1' || !fs.existsSync(BRIDGE_SCRIPT)) {
    return Promise.resolve(null);
  }

  return new Promise((resolve) => {
    let settled = false;
    const finish = (result: {port: number; proc: ChildProcess} | null) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve(result);
      }
    };

    let proc: ChildProcess;
    try {
      proc = spawn('python3', [BRIDGE_SCRIPT], {
        cwd: path.join(__dirname, 'feature-phone-quiz'),
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch {
      finish(null);
      return;
    }

    const timer = setTimeout(() => {
      try {
        proc.kill('SIGTERM');
      } catch {
        // ignore kill error
      }
      finish(null);
    }, timeoutMs);

    let buffer = '';
    proc.stdout?.on('data', (chunk: Buffer) => {
      buffer += chunk.toString('utf8');
      const match = buffer.match(/READY:(\d+)/);
      if (match) {
        finish({port: Number(match[1]), proc});
      }
    });

    proc.stderr?.on('data', (chunk: Buffer) => {
      const text = chunk.toString('utf8').trim();
      if (text) console.error('[python-backend]', text);
    });

    proc.on('error', () => {
      finish(null);
    });

    proc.on('exit', () => {
      finish(null);
    });
  });
}

async function initBackend(): Promise<BackendMode> {
  const py = await tryStartPythonBridge();
  if (py) {
    return {kind: 'python', port: py.port, proc: py.proc};
  }
  console.warn('[server] Python bridge unavailable; activating built-in Node SQLite backend.');
  return {kind: 'node', router: createNodeFallbackRouter()};
}

function main() {
  const app = express();

  let activeBackend: BackendMode | null = null;
  const backendReady: Promise<BackendMode> = initBackend().then((backend) => {
    activeBackend = backend;
    return backend;
  });

  const cleanup = () => {
    if (activeBackend?.kind === 'python' && !activeBackend.proc.killed) {
      try {
        activeBackend.proc.kill('SIGTERM');
      } catch {
        // ignore cleanup error
      }
    }
  };
  process.on('SIGINT', () => {
    cleanup();
    process.exit(0);
  });
  process.on('SIGTERM', () => {
    cleanup();
    process.exit(0);
  });
  process.on('exit', cleanup);

  app.get('/healthz', (_req, res) => {
    res.status(200).json({status: 'ok'});
  });

  // Route /api/* either to Python bridge or built-in Node SQLite fallback
  app.use('/api', async (req, res, next) => {
    try {
      const backend = activeBackend || (await backendReady);
      if (backend.kind === 'node') {
        return backend.router(req, res, next);
      }

      const proxyReq = http.request(
        {
          hostname: '127.0.0.1',
          port: backend.port,
          path: req.originalUrl,
          method: req.method,
          headers: {
            ...req.headers,
            host: `127.0.0.1:${backend.port}`,
          },
        },
        (proxyRes) => {
          res.writeHead(proxyRes.statusCode || 500, proxyRes.headers);
          proxyRes.pipe(res, {end: true});
        },
      );

      proxyReq.on('error', (err) => {
        if (!res.headersSent) {
          res.status(502).json({error: `Backend bridge error: ${err.message}`});
        }
      });

      req.pipe(proxyReq, {end: true});
    } catch (err) {
      next(err);
    }
  });

  // Serve separated static frontend (HTML5, CSS3, Vanilla JS)
  app.use(express.static(FRONTEND_DIR));

  app.get('*', (_req, res) => {
    res.sendFile(path.join(FRONTEND_DIR, 'index.html'));
  });

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`GraminSMS Quiz listening on http://0.0.0.0:${PORT} (frontend: ${FRONTEND_DIR})`);
  });
}

main();
