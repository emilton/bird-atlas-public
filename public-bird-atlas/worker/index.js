const stationOrigin = "__STATION_ORIGIN__";
// The build primes immutable artwork using the exact home-site bytes and hash.
const primedArtwork = /* BIRD_ATLAS_ARTWORK */ {};
const decodedArtwork = new Map();
const loginAssets = /* BIRD_ATLAS_LOGIN */ {};
const publicPaths = [
  /^\/(?:index\.html|activity\.css|activity\.js|station-feed\.js|clip\.(?:html|js|css))?$/,
  /^\/(?:push\.js|push-sw\.js|portal-presence\.js|manifest\.json)$/,
  /^\/api\/push\/(?:config|subscribe|unsubscribe|stars|test|status)$/,
  /^\/assets\/(?:[a-z0-9-]+\.png|artwork\.txt)$/,
  /^\/assets\/ios-alerts-example\.jpg$/,
  /^\/atlas\/(?:(?:index(?:-chicago|-boston|-environmental)?|about|status|settings)\.html|(?:articles|credits)\.json|preview-portraits\.js|guide-[a-f0-9]{16}\.(?:js|css)|README\.txt)$/,
  /^\/atlas\/species\/[a-z0-9-]+\.html$/,
  /^\/atlas\/species\/emoji\/[a-z0-9]+(?:-32)?\.png$/,
  /^\/atlas\/species\/(?:audio\/[a-z0-9-]+\.mp3|images\/[a-z0-9-]+\.jpg)$/,
  /^\/api\/activity\/(?:day|register|calls|recordings\/[0-9]{1,18})$/,
  /^\/api\/activity\/clips\/[0-9]{1,18}$/,
  /^\/api\/(?:status|display\/current\.png)$/,
  /^\/api\/detector(?:\/history)?$/,
  /^\/api\/microphones\/(?:stations|settings|listen|stop|reset|presence|(?:primary|all|[a-f0-9]{16})\/(?:day|register|calls|recordings\/[0-9]{1,18})|live\/[A-Za-z0-9_-]{32})$/,
  /^\/api\/microphones\/(?:primary|[a-f0-9]{16})\/clips\/[0-9]{1,18}$/,
];

function publicResponse(response) {
  const result = new Response(response.body, response);
  result.headers.set("X-Robots-Tag", "noindex, nofollow, noarchive, noimageindex");
  result.headers.set("Vary", "Cookie");
  result.headers.delete("WWW-Authenticate");
  if (/\bpublic\b/.test(result.headers.get("Cache-Control") || "")) {
    result.headers.set("Cache-Control", result.headers.get("Cache-Control").replace(/\bpublic\b/, "private"));
  } else if (!result.headers.has("Cache-Control") || result.status >= 400) {
    result.headers.set("Cache-Control", "no-store");
  }
  return result;
}

function sessionCookie(request) {
  const value = request.headers.get("Cookie") || "";
  return value.split(";").map(part => part.trim()).find(part => /^bird_atlas_session=[A-Za-z0-9._-]{1,256}$/.test(part)) || "";
}
function deniedResponse(response, request, pathname) {
  if ((response.status === 401 || response.status === 403) && /^(?:GET|HEAD)$/.test(request.method)
      && (pathname === "/" || pathname.endsWith(".html"))) {
    const url = new URL(request.url);
    return publicResponse(new Response(null, {status:303,headers:{Location:"/login?next=" + encodeURIComponent(pathname + url.search)}}));
  }
  return publicResponse(new Response(response.body, response));
}
async function boundedLoginBody(request) {
  if (!request.body) return new Uint8Array();
  const reader=request.body.getReader(), chunks=[];
  let size=0;
  for (;;) {
    const {done,value}=await reader.read();
    if (done) break;
    size+=value.length;
    if (size>2048) { await reader.cancel(); return null; }
    chunks.push(value);
  }
  const body=new Uint8Array(size);let offset=0;
  for(const chunk of chunks){body.set(chunk,offset);offset+=chunk.length;}
  return body;
}
function loginAsset(path, method) {
  const security = {"X-Robots-Tag":"noindex, nofollow, noarchive", "X-Content-Type-Options":"nosniff",
    "Referrer-Policy":"no-referrer", "X-Frame-Options":"DENY", "Cache-Control":"no-store",
    "Content-Security-Policy":"default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"};
  if (path === "/login-art.png") {
    const artwork = Object.values(primedArtwork)[0];
    if (!artwork) return new Response(null,{status:503});
    const bytes = Uint8Array.from(atob(artwork.data), character=>character.charCodeAt(0));
    return new Response(method === "HEAD" ? null : bytes,{headers:{...security,"Content-Type":"image/png","Cache-Control":"public, max-age=86400"}});
  }
  const name = path === "/login" ? "login.html" : path.slice(1);
  const mime = {"login.html":"text/html; charset=utf-8","login.css":"text/css; charset=utf-8","login.js":"application/javascript; charset=utf-8"}[name];
  return new Response(method === "HEAD" ? null : loginAssets[name], {headers:{...security,"Content-Type":mime}});
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (["/login","/login.css","/login.js","/login-art.png"].includes(url.pathname)) {
      return /^(?:GET|HEAD)$/.test(request.method) ? loginAsset(url.pathname,request.method) : new Response(null,{status:405});
    }
    const cookie = sessionCookie(request);
    if (["/auth/login","/auth/logout"].includes(url.pathname)) {
      if (request.method !== "POST") return new Response(null,{status:405});
      if (request.headers.get("Origin") !== url.origin) return new Response(null,{status:403});
      const size = Number(request.headers.get("Content-Length"));
      if (size > 2048) return new Response(null,{status:413});
      const headers = new Headers({"Origin":url.origin,"Content-Type":request.headers.get("Content-Type") || ""});
      if (cookie) headers.set("Cookie",cookie);
      try {
        const body=await boundedLoginBody(request);
        if(body===null)return new Response(null,{status:413});
        headers.set("Content-Length",String(body.length));
        const response = await fetch(stationOrigin + url.pathname, {method:"POST",body,headers,redirect:"manual"});
        return publicResponse(new Response(response.body,response));
      } catch { return publicResponse(new Response(JSON.stringify({error:"Sign-in is temporarily unavailable. Please try again."}),{status:502,headers:{"Content-Type":"application/json"}})); }
    }
    const save = request.method === "POST" && url.pathname === "/api/detector";
    const control = request.method === "POST" && /^\/api\/microphones\/(?:settings|listen|stop|reset)$/.test(url.pathname);
    const push = request.method === "POST" && /^\/api\/push\/(?:subscribe|unsubscribe|stars|test|status)$/.test(url.pathname);
    const presence = request.method === "POST" && url.pathname === "/api/microphones/presence";
    const write = save || control || push || presence;
    if (!write && request.method !== "GET" && request.method !== "HEAD") {
      return new Response(null, { status: 405, headers: { Allow: "GET, HEAD" } });
    }

    if (write && request.headers.get("Origin") !== url.origin) return new Response(null, {status: 403});
    const pathname = url.pathname.replace(/^\/birds(?:\/|$)/, "/").replace(/^\/atlas\/?$/, "/atlas/index.html");
    if (!publicPaths.some(pattern => pattern.test(pathname))) {
      return new Response("Page not found", { status: 404 });
    }
    if (pathname !== url.pathname) {
      url.pathname = pathname;
      return Response.redirect(url.href, 302);
    }


    // Only content-versioned public artwork belongs in the shared edge cache.
    const version = url.searchParams.get("v");
    const artwork = /^(?:GET|HEAD)$/.test(request.method)
      && /^\/assets\/[a-z0-9-]+\.png$/.test(pathname)
      && [...url.searchParams].length === 1 && /^[a-f0-9]{16}$/.test(version || "")
      && !request.headers.has("Range") && !request.headers.has("If-Range");
    // Cached bytes still require the same origin-side password check.
    if (artwork) {
      try {
        const checkHeaders = new Headers({"Cache-Control":"no-store"});
        if (cookie) checkHeaders.set("Cookie", cookie);
        const check = await fetch(stationOrigin + "/auth/check", {headers:checkHeaders, redirect:"manual"});
        if (check.status !== 204) {
          if (check.status === 401 || check.status === 403) return deniedResponse(check, request, pathname);
          return publicResponse(new Response("Bird Atlas is temporarily unavailable.", {status:502}));
        }
      } catch {
        return publicResponse(new Response("Bird Atlas is temporarily unavailable.", {status:502}));
      }
    }
    const primed = artwork && primedArtwork[pathname + "?v=" + version];
    if (primed) {
      let bytes = decodedArtwork.get(version);
      if (!bytes) {
        bytes = Uint8Array.from(atob(primed.data), character => character.charCodeAt(0));
        decodedArtwork.set(version, bytes);
      }
      const etag = '"' + primed.sha256 + '"';
      const unchanged = request.headers.get("If-None-Match") === etag;
      const response = new Response(request.method === "HEAD" || unchanged ? null : bytes, {
        status: unchanged ? 304 : 200,
        headers: {"Content-Type":"image/png", "Cache-Control":"public, max-age=31536000, immutable",
          "ETag":etag, "X-Bird-Atlas-Cache":"HIT", "X-Bird-Atlas-Cache-Tier":"prewarmed",
          "X-Content-Type-Options":"nosniff", "Referrer-Policy":"no-referrer", "X-Frame-Options":"DENY"}
      });
      if (!unchanged) response.headers.set("Content-Length", String(bytes.length));
      return publicResponse(response);
    }
    const cache = artwork ? globalThis.caches?.default : null;
    const key = cache ? new Request(url.href) : null;
    if (cache) {
      const cached = await cache.match(key).catch(() => undefined);
      if (cached) {
        const response = new Response(request.method === "HEAD" ? null : cached.body, cached);
        response.headers.set("X-Bird-Atlas-Cache", "HIT");
        return publicResponse(response);
      }
    }

    const headers = new Headers();
    headers.set("Cache-Control", "no-cache");
    if (cookie) headers.set("Cookie", cookie);
    if (write) {
      for (const name of ["Origin", "Content-Type", "If-Match", "X-Bird-Atlas-Password"]) {
        if (request.headers.has(name)) headers.set(name, request.headers.get(name));
      }
    }
    for (const name of ["Range", "If-Range", "If-None-Match", "If-Modified-Since", "Accept"]) {
      if (request.headers.has(name)) headers.set(name, request.headers.get(name));
    }
    try {
      const upstream = await fetch(stationOrigin + (save ? "/settings-save" : pathname + url.search), {
        method: request.method,
        body: write ? request.body : undefined,
        headers,
        redirect: "manual",
      });
      if (upstream.status === 401 || upstream.status === 403) return deniedResponse(upstream,request,pathname);
      if (upstream.status >= 300 && upstream.status < 400 && upstream.status !== 304) {
        return new Response("Bird Atlas is temporarily unavailable.", { status: 502 });
      }
      let response = new Response(upstream.body, upstream);
      if (artwork) response.headers.set("X-Bird-Atlas-Cache", "MISS");
      const size = Number(response.headers.get("Content-Length"));
      if (cache && request.method === "GET" && response.status === 200
          && response.headers.get("Content-Type")?.split(";")[0] === "image/png"
          && !response.headers.has("Set-Cookie") && size > 0 && size <= 2 * 1024 * 1024) {
        const bytes = await response.arrayBuffer();
        const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))]
          .map(byte => byte.toString(16).padStart(2, "0")).join("");
        response = new Response(bytes, response);
        if (hash.startsWith(version)) {
          response.headers.set("Cache-Control", "public, max-age=31536000, immutable");
          for (const name of ["Expires", "CDN-Cache-Control", "Cloudflare-CDN-Cache-Control", "Pragma"])
            response.headers.delete(name);
          const saving = cache.put(key, response.clone()).catch(error => {
            console.warn("Bird Atlas artwork cache storage failed", error.message);
          });
          if (ctx?.waitUntil) ctx.waitUntil(saving);
          else await saving;
        }
      }
      if (upstream.status >= 400 || /^\/(?:push(?:-sw)?\.js|manifest\.json)$/.test(pathname)) {
        response.headers.set("Cache-Control", "no-store");
        response.headers.delete("Expires");
      }
      return publicResponse(response);
    } catch {
      return new Response("Bird Atlas is temporarily unavailable.", { status: 502 });
    }
  },
};
