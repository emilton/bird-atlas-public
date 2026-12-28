# Bird Atlas online address

There is one Bird Atlas website on the home server. The online address is a thin forwarding proxy to the same app opened by [http://bird-atlas/](http://bird-atlas/). Both addresses show the same combined microphone activity, selector, register, guide, settings and original/enhanced recordings. No public dashboard build or separate public observation store is deployed.

Public viewing uses the illustrated Bird Atlas sign-in page with a single password. Successful sign-in creates a signed seven-day HttpOnly, Secure, SameSite=Strict session cookie for pages, data, recordings and live-feed requests. The password is never stored in the browser by the application. The origin enforces the same check, so bypassing the public Site URL does not bypass authentication. The private `http://bird-atlas/` bookmark continues to use its existing tailnet boundary.

The home gateway uses the loopback `bird-atlas-access.service` verifier. The default uses the station password. The [access guide](../station-container/access/README.md) explains how to set a separate viewing password, rotate it and check the saved verifier. An owner-only, separate check credential supports native deployment verification. Failed sign-ins have a bounded request budget, and successful verifications are briefly cached using a credential digest. The service logs neither credentials nor URLs.

The forwarding worker permits the site's named assets and APIs and forwards them through the existing HTTPS origin under `/live/`. The origin proxy passes page and read requests to the bookmark gateway on loopback port 18767. Settings changes and live-feed grants use the existing station password online; the private bookmark also supports the owner's verified tailnet identity. Only the Bird Atlas session cookie is forwarded on normal requests. Login/logout are bounded same-origin POST routes. Other cookies, authorization headers and client-supplied owner headers are discarded. Recording requests retain byte ranges and stream without buffering.

Set `BIRD_ATLAS_STATION_ORIGIN` to your own HTTPS gateway URL including its `/live` path. Keep the hosting manifest in `.openai/hosting.json` outside version control. Build with `bash scripts/build.sh`, then run `node scripts/validate-artifact.mjs`, `node scripts/test-login.mjs` and `node scripts/test-artwork-cache.mjs`. Confirm the gateway rejects anonymous requests before publishing the proxy. The proxy contains no dashboard assets or station data.

Use the [home website updater](../station-container/README.md#update-both-home-dashboards) for normal website changes. Its bundle contains one `site/` directory. Deployment verifies matching assets, combined day/register data and original/enhanced playback through both gateways, then retains the previous working release and restore configuration.

Content-versioned public PNG artwork is cached at the forwarding edge after its SHA-256 prefix is verified. Cached artwork uses `Cache-Control: private, max-age=31536000, immutable`; `X-Bird-Atlas-Cache` reports `HIT` or `MISS`. Live data, settings, recording requests, ranges, and responses carrying cookies stay outside this artwork cache.

The proxy build prewarms only the exact current woodland background, keyed by its SHA-256 version. This is an immutable artwork cache, not another dashboard: unknown content versions continue to the home site. `X-Bird-Atlas-Cache-Tier: prewarmed` identifies that direct response. Keep its cached bytes identical to the home asset when refreshing this entry.

Every artwork cache hit first verifies the viewing credential at the origin. Cached bytes fail closed if authentication is unavailable. Responses vary on Cookie and request no indexing.

The login illustration uses the existing woodland artwork. Login-only presentation assets are public; authenticated caches and all station data remain gated. Sessions expire after seven days and are invalidated when the configured password verifier or username changes.
