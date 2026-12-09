import { createApp } from './app';
import { env } from './env';
import { prisma } from './prisma';

const app = createApp();

const server = app.listen(env.port, '0.0.0.0', () => {
  console.log(`[api] Databunk API listening on http://0.0.0.0:${env.port} (${env.nodeEnv})`);
});

server.on('error', (error: NodeJS.ErrnoException) => {
  if (error.code === 'EADDRINUSE') {
    console.error(`[api] Port ${env.port} is already in use. Set PORT to a free port.`);
  } else {
    console.error('[api] Server error:', error);
  }
  process.exit(1);
});

let shuttingDown = false;

async function shutdown(signal: string) {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log(`[api] Received ${signal}, shutting down...`);

  const forceExit = setTimeout(() => {
    console.error('[api] Forcing exit after 10s');
    process.exit(1);
  }, 10_000);
  forceExit.unref();

  server.close(async (error) => {
    if (error) console.error('[api] Error closing server:', error);
    await prisma.$disconnect().catch((disconnectError) => {
      console.error('[api] Error disconnecting Prisma:', disconnectError);
    });
    process.exit(error ? 1 : 0);
  });
}

process.on('SIGTERM', () => void shutdown('SIGTERM'));
process.on('SIGINT', () => void shutdown('SIGINT'));
