// GitHub OAuth handler for Sveltia CMS (/admin/), hosted on the site's own
// domain as a Cloudflare Pages Function. Handles two routes:
//   GET /oauth/authorize  — start the flow (redirect to GitHub)
//   GET /oauth/callback   — exchange the code and hand the token to the CMS
//
// Requires two Pages environment variables (never hardcode these):
//   GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET
// These come from a GitHub OAuth App whose callback URL is
//   https://kairos56.com/oauth/callback
//
// Implements the Decap / Netlify-CMS postMessage handshake so Sveltia CMS
// receives the access token from the popup window.

const PROVIDER = 'github';

function randomState() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

function parseCookies(header) {
  const out = {};
  if (!header) return out;
  for (const part of header.split(';')) {
    const idx = part.indexOf('=');
    if (idx === -1) continue;
    const k = part.slice(0, idx).trim();
    const v = part.slice(idx + 1).trim();
    if (k) out[k] = decodeURIComponent(v);
  }
  return out;
}

// HTML page that performs the CMS postMessage handshake.
// `status` is 'success' or 'error'; `payload` is the object to send.
function handshakePage(status, payload) {
  const message = `authorization:${PROVIDER}:${status}:${JSON.stringify(payload)}`;
  return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Signing in…</title></head>
<body>
<p>Completing sign-in… you can close this window if it does not close automatically.</p>
<script>
(function () {
  var message = ${JSON.stringify(message)};
  function receiveMessage(e) {
    // The CMS (opener) replies once it is ready to receive the token.
    window.opener.postMessage(message, e.origin);
    window.removeEventListener('message', receiveMessage, false);
  }
  window.addEventListener('message', receiveMessage, false);
  // Announce we are authorizing; the opener will respond, then we send the token.
  window.opener.postMessage('authorizing:${PROVIDER}', '*');
})();
</script>
</body>
</html>`;
}

function htmlResponse(body, status = 200) {
  return new Response(body, {
    status,
    headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-store',
    },
  });
}

async function handleAuthorize(url, env) {
  const clientId = env.GITHUB_CLIENT_ID;
  if (!clientId) {
    return htmlResponse('<p>OAuth is not configured: GITHUB_CLIENT_ID is missing.</p>', 500);
  }

  const state = randomState();
  const redirectUri = `${url.origin}/oauth/callback`;

  const authUrl = new URL('https://github.com/login/oauth/authorize');
  authUrl.searchParams.set('client_id', clientId);
  authUrl.searchParams.set('redirect_uri', redirectUri);
  authUrl.searchParams.set('scope', 'repo');
  authUrl.searchParams.set('state', state);

  return new Response(null, {
    status: 302,
    headers: {
      Location: authUrl.toString(),
      // HttpOnly + Secure + SameSite=Lax; short-lived; cleared after callback.
      'Set-Cookie': `oauth_state=${state}; Path=/oauth; HttpOnly; Secure; SameSite=Lax; Max-Age=600`,
      'Cache-Control': 'no-store',
    },
  });
}

async function handleCallback(request, url, env) {
  const clientId = env.GITHUB_CLIENT_ID;
  const clientSecret = env.GITHUB_CLIENT_SECRET;
  if (!clientId || !clientSecret) {
    return htmlResponse(handshakePage('error', { error: 'OAuth is not configured (missing client id/secret).' }));
  }

  const code = url.searchParams.get('code');
  const state = url.searchParams.get('state');
  const cookies = parseCookies(request.headers.get('Cookie'));
  const expectedState = cookies.oauth_state;

  const clearCookie = 'oauth_state=; Path=/oauth; HttpOnly; Secure; SameSite=Lax; Max-Age=0';

  if (!code || !state || !expectedState || state !== expectedState) {
    return new Response(
      handshakePage('error', { error: 'Invalid OAuth state. Please try signing in again.' }),
      { status: 400, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Set-Cookie': clearCookie } },
    );
  }

  let tokenData;
  try {
    const tokenRes = await fetch('https://github.com/login/oauth/access_token', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'User-Agent': 'kairos56-cms-auth',
      },
      body: JSON.stringify({ client_id: clientId, client_secret: clientSecret, code }),
    });
    tokenData = await tokenRes.json();
  } catch (err) {
    return new Response(
      handshakePage('error', { error: 'Failed to reach GitHub for token exchange.' }),
      { status: 502, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Set-Cookie': clearCookie } },
    );
  }

  const token = tokenData && tokenData.access_token;
  if (!token) {
    return new Response(
      handshakePage('error', { error: (tokenData && (tokenData.error_description || tokenData.error)) || 'No access token returned.' }),
      { status: 401, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Set-Cookie': clearCookie } },
    );
  }

  return new Response(
    handshakePage('success', { token, provider: PROVIDER }),
    { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Set-Cookie': clearCookie } },
  );
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);

  if (url.pathname.endsWith('/oauth/authorize')) {
    return handleAuthorize(url, env);
  }
  if (url.pathname.endsWith('/oauth/callback')) {
    return handleCallback(request, url, env);
  }

  return new Response('Not found.', {
    status: 404,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });
}
