import { describe, it, expect, vi, beforeEach } from 'vitest';
import { POST as dispatchHandler } from '@/app/api/builds/dispatch/route';
import { GET as buildsHandler } from '@/app/api/builds/route';
import { GET as formulasHandler } from '@/app/api/formulas/route';
import { initDatabase } from '@/lib/dispatch-store';
import { resetRateLimiter } from '@/lib/rate-limiter';
import { createSignedSessionCookie } from '@/lib/auth';
import { clearWorkflowRunsCache } from '@/lib/github-client';
import { setCatalogCacheForTesting } from '@/lib/formula-service';

describe('Builds and Formulas API Routes', () => {
  let authCookie: string;

  beforeEach(async () => {
    process.env.NEXTAUTH_SECRET = 'test-secret-key-32-chars-long-12345';
    delete process.env.GITHUB_TOKEN;
    delete process.env.GITHUB_PAT;
    authCookie = `nal_session=${createSignedSessionCookie({ name: 'jaewook', email: 'jaewook@nal.local' })}`;
    await initDatabase(':memory:');
    resetRateLimiter();
    clearWorkflowRunsCache();
    setCatalogCacheForTesting(null as any, 0);
    vi.restoreAllMocks();
  });

  it('rejects unauthenticated dispatch requests with 401', async () => {
    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: 'ffmpeg-nal' }),
      headers: { 'Content-Type': 'application/json' },
    });
    const res = await dispatchHandler(req);
    expect(res.status).toBe(401);
  });

  it('rejects cross-origin dispatch requests with 403', async () => {
    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: 'ffmpeg-nal' }),
      headers: {
        'Content-Type': 'application/json',
        cookie: authCookie,
        origin: 'https://evil-attacker.com',
      },
    });
    const res = await dispatchHandler(req);
    expect(res.status).toBe(403);
  });

  it('rejects invalid formula names with 400', async () => {
    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: '../../bad-path' }),
      headers: { 'Content-Type': 'application/json', cookie: authCookie },
    });
    const res = await dispatchHandler(req);
    expect(res.status).toBe(400);
  });

  it('rejects path traversal and flag injections with 400', async () => {
    const makeBadReq = (formula: string) =>
      new Request('http://localhost:3000/api/builds/dispatch', {
        method: 'POST',
        body: JSON.stringify({ formula }),
        headers: { 'Content-Type': 'application/json', cookie: authCookie },
      });

    const res1 = await dispatchHandler(makeBadReq('..'));
    expect(res1.status).toBe(400);

    const res2 = await dispatchHandler(makeBadReq('-f'));
    expect(res2.status).toBe(400);
  });

  it('accepts valid dispatch request and records attribution in SQLite', async () => {
    process.env.GITHUB_TOKEN = 'test-token-123';
    let dispatchedBody: any = null;
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any, init?: any) => {
      if (String(url).includes('/dispatches')) {
        dispatchedBody = JSON.parse(init?.body || '{}');
        return { ok: true, status: 204 } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    });

    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: 'ffmpeg-nal', force: true, with_deps: true }),
      headers: {
        'Content-Type': 'application/json',
        cookie: authCookie,
      },
    });

    const res = await dispatchHandler(req);
    expect(res.status).toBe(202);
    const data = await res.json();
    expect(data.success).toBe(true);
    expect(data.formula).toBe('ffmpeg-nal');
    expect(data.requested_by).toBe('jaewook');
    expect(dispatchedBody.inputs).toEqual({
      formulas: 'ffmpeg-nal',
      force: true,
      with_deps: true,
    });
  });

  it('returns 502 when GitHub Actions workflow dispatch fails', async () => {
    process.env.GITHUB_TOKEN = 'test-token-123';
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any) => {
      if (String(url).includes('/dispatches')) {
        return { ok: false, status: 403, text: async () => 'Resource not accessible' } as Response;
      }
      return { ok: false, status: 404 } as Response;
    });

    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: 'ffmpeg-nal' }),
      headers: {
        'Content-Type': 'application/json',
        cookie: authCookie,
      },
    });

    const res = await dispatchHandler(req);
    expect(res.status).toBe(502);
    const data = await res.json();
    expect(data.error).toBe('Dispatch failed');
  });

  it('enforces rate limit of 3 dispatches per user and returns 429', async () => {
    process.env.GITHUB_TOKEN = 'test-token-123';
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any) => {
      if (String(url).includes('/dispatches')) {
        return { ok: true, status: 204 } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    });

    const makeReq = () =>
      new Request('http://localhost:3000/api/builds/dispatch', {
        method: 'POST',
        body: JSON.stringify({ formula: 'ffmpeg-nal' }),
        headers: {
          'Content-Type': 'application/json',
          cookie: authCookie,
        },
      });

    await dispatchHandler(makeReq());
    await dispatchHandler(makeReq());
    await dispatchHandler(makeReq());

    const fourth = await dispatchHandler(makeReq());
    expect(fourth.status).toBe(429);
    const body = await fourth.json();
    expect(body.error).toBe('Too Many Requests');
  });

  it('GET /api/formulas returns catalog of formulas', async () => {
    const mockReleases = [
      {
        tag_name: 'ffmpeg.9.0.2_1',
        name: 'ffmpeg 9.0.2_1',
        html_url: 'https://github.com/Jaewoook/homebrew-nal/releases/tag/ffmpeg.9.0.2_1',
        published_at: '2026-10-14T16:41:32Z',
        assets: [
          {
            name: 'ffmpeg-9.0.2_1.sequoia.bottle.1.tar.gz',
            size: 22173600,
            browser_download_url:
              'https://github.com/Jaewoook/homebrew-nal/releases/download/ffmpeg.9.0.2_1/ffmpeg-9.0.2_1.sequoia.bottle.1.tar.gz',
          },
        ],
      },
    ];

    vi.spyOn(global, 'fetch').mockImplementation(async (url: any) => {
      if (String(url).includes('/releases')) {
        return { ok: true, json: async () => mockReleases } as Response;
      }
      return { ok: false, status: 404 } as Response;
    });

    const req = new Request('http://localhost:3000/api/formulas');
    const res = await formulasHandler(req);
    expect(res.status).toBe(200);
    const data = await res.json();
    expect(data.formulas).toBeDefined();
    expect(Array.isArray(data.formulas)).toBe(true);
    expect(data.total).toBeGreaterThanOrEqual(20);
    const ffmpeg = data.formulas.find((f: any) => f.name === 'ffmpeg');
    expect(ffmpeg).toBeDefined();
    expect(ffmpeg.releaseTag).toBe('ffmpeg.9.0.2_1');
    expect(ffmpeg.bottleUrl).toContain('ffmpeg-9.0.2_1');
  });

  it('GET /api/builds returns list of active and recent runs', async () => {
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any) => {
      if (String(url).includes('/actions/runs')) {
        return {
          ok: true,
          json: async () => ({
            workflow_runs: [
              {
                id: 1001,
                name: 'Build Bottle',
                display_title: 'Build ffmpeg bottle',
                status: 'completed',
                conclusion: 'success',
                event: 'push',
                created_at: '2026-10-21T00:00:00Z',
                updated_at: '2026-10-21T00:05:00Z',
                html_url: 'https://github.com/Jaewoook/homebrew-nal/actions/runs/1001',
                triggering_actor: { login: 'Jaewoook' },
              },
            ],
          }),
        } as Response;
      }
      return { ok: false, status: 404 } as Response;
    });

    const res = await buildsHandler();
    expect(res.status).toBe(200);
    const data = await res.json();
    expect(data.runs).toBeDefined();
    expect(Array.isArray(data.runs)).toBe(true);
    expect(data.runs).toHaveLength(1);
    expect(data.runs[0].id).toBe(1001);
  });

  it('GET /api/builds returns 502 with error message when GitHub API fails', async () => {
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any) => {
      if (String(url).includes('/actions/runs')) {
        return { ok: false, status: 503, statusText: 'Service Unavailable' } as Response;
      }
      return { ok: false, status: 404 } as Response;
    });

    const res = await buildsHandler();
    expect(res.status).toBe(502);
    const data = await res.json();
    expect(data.error).toBe('Failed to fetch build runs');
    expect(data.runs).toEqual([]);
  });

  it('POST /api/builds/dispatch forwards type: cask as casks input to GitHub Actions', async () => {
    process.env.GITHUB_TOKEN = 'test-token-123';
    let dispatchedBody: any = null;
    vi.spyOn(global, 'fetch').mockImplementation(async (url: any, init?: any) => {
      if (String(url).includes('/dispatches')) {
        dispatchedBody = JSON.parse(init?.body || '{}');
        return { ok: true, status: 204 } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    });

    const req = new Request('http://localhost:3000/api/builds/dispatch', {
      method: 'POST',
      body: JSON.stringify({ formula: 'ghostty', type: 'cask', force: true }),
      headers: {
        'Content-Type': 'application/json',
        cookie: authCookie,
      },
    });

    const res = await dispatchHandler(req);
    expect(res.status).toBe(202);
    expect(dispatchedBody.inputs).toEqual({
      casks: 'ghostty',
      force: true,
      with_deps: false,
    });
  });
});
