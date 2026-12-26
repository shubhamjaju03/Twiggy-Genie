// Cloudflare Pages advanced mode. Forward only the documented API surface.
const origin = 'https://twiggy-genie-s9m3.onrender.com';
const apiHeaders = ['accept', 'authorization', 'content-type', 'mcp-protocol-version',
  'mcp-session-id', 'last-event-id'];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    if (path !== '/mcp' && path !== '/health' && !path.startsWith('/api/')) {
      const result = await env.ASSETS.fetch(request);
      const response = new Response(result.body, result);
      response.headers.set('X-Content-Type-Options', 'nosniff');
      response.headers.set('Referrer-Policy', 'no-referrer');
      response.headers.set('Content-Security-Policy',
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'");
      return response;
    }
    const from = request.headers.get('origin');
    if (from && from !== url.origin) return new Response('Origin rejected', {status:403});
    const headers = new Headers();
    for (const key of apiHeaders) {
      if (request.headers.has(key)) headers.set(key, request.headers.get(key));
    }
    if (Number(request.headers.get('content-length')) > 64000) {
      return new Response('Payload too large', {status:413});
    }
    const target = new URL(origin);
    target.pathname = path;
    target.search = url.search;
    const upstream = await fetch(target, {method:request.method, body:request.body,
      headers, redirect:'manual', cf:{cacheEverything:false, cacheTtl:0}});
    const response = new Response(upstream.body, upstream);
    response.headers.set('Cache-Control', 'private, no-store');
    response.headers.delete('set-cookie');
    return response;
  }
};
