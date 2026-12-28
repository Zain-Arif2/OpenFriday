import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv('VITE_API_URL', '');
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('selected model preference API', () => {
  it('loads the model name saved by the server', async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ model: 'groq/meta-llama/model-id' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    const { fetchSelectedModel } = await import('./api');

    await expect(fetchSelectedModel()).resolves.toBe('groq/meta-llama/model-id');
    expect(fetchMock.mock.calls[0][0]).toBe('/v1/preferences/model');
  });

  it('saves only the selected model name', async () => {
    fetchMock.mockResolvedValue(new Response('', { status: 200 }));
    const { saveSelectedModel } = await import('./api');

    await saveSelectedModel('groq/meta-llama/model-id');

    expect(fetchMock).toHaveBeenCalledWith(
      '/v1/preferences/model',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({ model: 'groq/meta-llama/model-id' }),
      }),
    );
  });
});
