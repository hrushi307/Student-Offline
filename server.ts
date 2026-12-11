/**
 * server.ts
 * AI Studio preview server on port 3000.
 * Spawns the Python backend bridge (feature-phone-quiz/backend/dev_bridge.py)
 * and serves the separated HTML/CSS/JS frontend (feature-phone-quiz/frontend/).
 */

import express from 'express';
import {spawn, ChildProcess} from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const FRONTEND_DIR = path.join(__dirname, 'feature-phone-quiz', 'frontend');
const BRIDGE_SCRIPT = path.join(__dirname, 'feature-phone-quiz', 'backend', 'dev_bridge.py');
const PORT = Number(process.env.PORT || 3000);

function startPythonBridge(): Promise<{port: number; proc: ChildProcess}> {
  return new Promise((resolve, reject) => {
    const proc = spawn('python3', [BRIDGE_SCRIPT], {
      cwd: path.join(__dirname, 'feature-phone-quiz'),
      stdio: ['ignore', 'pipe', 'pipe'],
    });

    let resolved = false;
    let buffer = '';

    proc.stdout.on('data', (chunk: Buffer) => {
      buffer += chunk.toString('utf8');
      const match = buffer.match(/READY:(\d+)/);
      if (match && !resolved) {
        resolved = true;
        resolve({port: Number(match[1]), proc});
      }
    });

    proc.stderr.on('data', (chunk: Buffer) => {
      console.error('[python-backend]', chunk.toString('utf8'));
    });

    proc.on('exit', (code) => {
      if (!resolved) {
        reject(new Error(`Python backend exited early with code ${code}`));
      }
    });
  });
}

async function main() {
  const {port: bridgePort, proc: bridgeProc} = await startPythonBridge();

  const cleanup = () => {
    if (!bridgeProc.killed) {
      bridgeProc.kill('SIGTERM');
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

  const app = express();

  // Proxy /api/* directly to the Python backend bridge
  app.use('/api', (req, res) => {
    const proxyReq = http.request(
      {
        hostname: '127.0.0.1',
        port: bridgePort,
        path: req.originalUrl,
        method: req.method,
        headers: {
          ...req.headers,
          host: `127.0.0.1:${bridgePort}`,
        },
      },
      (proxyRes) => {
        res.writeHead(proxyRes.statusCode || 500, proxyRes.headers);
        proxyRes.pipe(res, {end: true});
      },
    );

    proxyReq.on('error', (err) => {
      res.status(502).json({error: `Backend bridge error: ${err.message}`});
    });

    req.pipe(proxyReq, {end: true});
  });

  // Serve separated static frontend (HTML5, CSS3, Vanilla JS)
  app.use(express.static(FRONTEND_DIR));

  app.get('*', (_req, res) => {
    res.sendFile(path.join(FRONTEND_DIR, 'index.html'));
  });

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`GraminSMS Quiz running on http://0.0.0.0:${PORT} (Python bridge :${bridgePort})`);
  });
}

main().catch((err) => {
  console.error('Failed to start server:', err);
  process.exit(1);
});
