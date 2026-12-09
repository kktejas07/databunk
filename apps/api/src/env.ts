import 'dotenv/config';

function requireEnv(name: string): string {
  const value = process.env[name];
  if (!value || value.trim() === '') {
    console.error(`[config] Missing required environment variable: ${name}`);
    process.exit(1);
  }
  return value.trim();
}

function parsePort(value: string | undefined): number {
  const port = Number(value ?? 3000);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    console.error(`[config] PORT must be an integer between 1 and 65535 (received "${value}")`);
    process.exit(1);
  }
  return port;
}

export const env = {
  nodeEnv: process.env.NODE_ENV ?? 'development',
  port: parsePort(process.env.PORT),
  databaseUrl: requireEnv('DATABASE_URL'),
  /**
   * "*" (default), a single origin, or a comma-separated list of origins.
   * The web app is served same-origin through nginx, so this mainly matters
   * for the native app and for previews on other hosts.
   */
  corsOrigin: process.env.CORS_ORIGIN?.trim() || '*',
  trustProxy: process.env.TRUST_PROXY === '1' || process.env.TRUST_PROXY === 'true',
};

export const isProduction = env.nodeEnv === 'production';
