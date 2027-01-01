import cors from 'cors';
import express, { type ErrorRequestHandler, type RequestHandler } from 'express';
import rateLimit from 'express-rate-limit';
import helmet from 'helmet';
import { env } from './env';
import { prisma } from './prisma';

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const maxEmailLength = 254;

function normalizeEmail(input: unknown): string | null {
  if (typeof input !== 'string') return null;
  const email = input.trim().toLowerCase();
  if (email.length === 0 || email.length > maxEmailLength) return null;
  if (!emailPattern.test(email)) return null;
  return email;
}

async function waitlistCount(): Promise<number> {
  return prisma.waitlistEntry.count();
}

const joinLimiter = rateLimit({
  windowMs: 10 * 60 * 1000,
  limit: 10,
  standardHeaders: 'draft-7',
  legacyHeaders: false,
  message: {
    error: {
      code: 'too_many_requests',
      message: 'Too many attempts. Please try again in a few minutes.',
    },
  },
});

const jsonBody: RequestHandler = express.json({ limit: '8kb' });

export function createApp() {
  const app = express();

  // Behind nginx (and Dokploy's proxy) we need the real client IP for rate limiting.
  if (env.trustProxy) app.set('trust proxy', 1);

  app.disable('x-powered-by');
  app.use(helmet({ crossOriginResourcePolicy: false }));

  const allowedOrigins =
    env.corsOrigin === '*'
      ? '*'
      : env.corsOrigin
          .split(',')
          .map((origin) => origin.trim())
          .filter(Boolean);

  app.use(cors({ origin: allowedOrigins, methods: ['GET', 'POST', 'OPTIONS'] }));

  app.get('/api', (_req, res) => {
    res.json({
      name: 'databunk-api',
      status: 'running',
      endpoints: ['GET /api/health', 'GET /api/waitlist/stats', 'POST /api/waitlist'],
    });
  });

  app.get('/api/health', async (_req, res) => {
    try {
      await prisma.$queryRaw`SELECT 1`;
      res.json({ status: 'ok', database: 'up', uptimeSeconds: Math.round(process.uptime()) });
    } catch {
      res.status(503).json({ status: 'degraded', database: 'down' });
    }
  });

  app.get('/api/waitlist/stats', async (_req, res, next) => {
    try {
      const count = await waitlistCount();
      res.setHeader('Cache-Control', 'no-store');
      res.json({ count });
    } catch (error) {
      next(error);
    }
  });

  app.post('/api/waitlist', joinLimiter, jsonBody, async (req, res, next) => {
    const email = normalizeEmail(req.body?.email);

    if (!email) {
      res.status(400).json({
        error: {
          code: 'invalid_email',
          message: 'Please enter a valid email address.',
        },
      });
      return;
    }

    const source =
      typeof req.body?.source === 'string' && req.body.source.length <= 64
        ? req.body.source.trim() || 'coming-soon'
        : 'coming-soon';

    try {
      const existing = await prisma.waitlistEntry.findUnique({ where: { email } });

      if (existing) {
        res.json({ status: 'already_joined', count: await waitlistCount() });
        return;
      }

      await prisma.waitlistEntry.create({ data: { email, source } });
      const count = await waitlistCount();
      res.status(201).json({ status: 'joined', count });
    } catch (error) {
      // Two requests can race between findUnique and create; treat the
      // unique violation as "already joined" instead of an error.
      if (
        typeof error === 'object' &&
        error !== null &&
        'code' in error &&
        (error as { code?: string }).code === 'P2002'
      ) {
        res.json({ status: 'already_joined', count: await waitlistCount() });
        return;
      }
      next(error);
    }
  });

  app.use('/api', (_req, res) => {
    res.status(404).json({
      error: { code: 'not_found', message: 'Endpoint not found.' },
    });
  });

  const errorHandler: ErrorRequestHandler = (error, _req, res, _next) => {
    // The JSON reader reports a broken (400) or too large (413) request with its own status.
    const status = (error as { status?: number } | null)?.status;
    if (status && status >= 400 && status < 500) {
      res.status(status).json({
        error: { code: 'bad_request', message: 'The request could not be read.' },
      });
      return;
    }
    console.error('[api] Unhandled error:', error);
    res.status(500).json({
      error: { code: 'internal_error', message: 'Something went wrong. Please try again.' },
    });
  };
  app.use(errorHandler);

  return app;
}
