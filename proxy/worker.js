// Cloudflare Worker: tiny proxy for the Sportlink Club.Dataservice.
//
// Why: Sportlink blocks GitHub Actions runners, so the workflows call this
// worker instead, and the worker calls Sportlink.
//
// Only forwards GET requests to a few data.sportlink.com endpoints and to
// binaries.sportlink.com (club logos), and requires the X-Proxy-Key header to
// match the PROXY_KEY secret, so it can't be used as an open proxy.
//
// Deploy: Cloudflare dashboard → Workers & Pages → Create → "Hello World" →
// Edit code → paste this file → Deploy. Then Settings → Variables and Secrets →
// add secret PROXY_KEY (a long random string).

const DATA_HOST = "https://data.sportlink.com";
const ALLOWED_PATHS = ["/programma", "/uitslagen", "/wedstrijd-informatie"];
const BINARY_PREFIX = "https://binaries.sportlink.com/";

export default {
  async fetch(request, env) {
    if (request.method !== "GET") {
      return new Response("method not allowed", { status: 405 });
    }
    if (!env.PROXY_KEY || request.headers.get("x-proxy-key") !== env.PROXY_KEY) {
      return new Response("forbidden", { status: 403 });
    }

    const url = new URL(request.url);
    let upstream;
    if (url.pathname === "/binary") {
      upstream = url.searchParams.get("u") || "";
      if (!upstream.startsWith(BINARY_PREFIX)) {
        return new Response("bad binary url", { status: 400 });
      }
    } else if (ALLOWED_PATHS.includes(url.pathname)) {
      upstream = DATA_HOST + url.pathname + url.search;
    } else {
      return new Response("not found", { status: 404 });
    }

    const r = await fetch(upstream, { headers: { accept: "*/*" } });
    return new Response(r.body, {
      status: r.status,
      headers: { "content-type": r.headers.get("content-type") || "application/octet-stream" },
    });
  },
};
