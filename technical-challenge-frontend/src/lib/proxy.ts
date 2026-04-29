type ProxyOptions = {
  baseUrl: string | undefined;
  path: string[];
  request: Request;
  headers?: Record<string, string>;
  retryAttempts?: number;
};

function delay(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function parseRetryAfterSeconds(value: string | null) {
  if (!value) {
    return null;
  }

  const asNumber = Number(value);
  if (Number.isFinite(asNumber) && asNumber >= 0) {
    return asNumber;
  }

  const asDate = Date.parse(value);
  if (Number.isNaN(asDate)) {
    return null;
  }

  const diffMs = asDate - Date.now();
  return diffMs > 0 ? diffMs / 1000 : 0;
}

function buildTargetUrl(baseUrl: string, path: string[], requestUrl: string) {
  const normalizedBase = baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`;
  const url = new URL(normalizedBase);
  const request = new URL(requestUrl);
  const basePath = url.pathname.replace(/\/$/, "");
  const extraPath = path.map(encodeURIComponent).join("/");
  url.pathname = extraPath ? `${basePath}/${extraPath}` : basePath;
  url.search = request.search;
  return url;
}

export async function proxyRequest({
  baseUrl,
  path,
  request,
  headers = {},
  retryAttempts = 0,
}: ProxyOptions) {
  if (!baseUrl) {
    return Response.json(
      { message: "Missing upstream base URL configuration." },
      { status: 500 },
    );
  }

  const targetUrl = buildTargetUrl(baseUrl, path, request.url);
  const requestHeaders = new Headers();
  const contentType = request.headers.get("content-type");

  if (contentType) {
    requestHeaders.set("content-type", contentType);
  }

  for (const [key, value] of Object.entries(headers)) {
    requestHeaders.set(key, value);
  }

  try {
    const body =
      request.method === "GET" || request.method === "HEAD"
        ? undefined
        : await request.text();

    let upstream: Response | null = null;
    let lastError: Error | null = null;

    for (let attempt = 0; attempt <= retryAttempts; attempt += 1) {
      try {
        upstream = await fetch(targetUrl, {
          method: request.method,
          headers: requestHeaders,
          body,
          cache: "no-store",
        });

        if (upstream.status === 429 && attempt < retryAttempts) {
          const retryAfter = parseRetryAfterSeconds(upstream.headers.get("retry-after"));
          await delay(Math.max(250, (retryAfter ?? 1) * 1000));
          continue;
        }

        if (upstream.status >= 500 && upstream.status <= 599 && attempt < retryAttempts) {
          await delay(500 * (attempt + 1));
          continue;
        }

        break;
      } catch (error) {
        lastError = error instanceof Error ? error : new Error("Proxy request failed.");
        if (attempt >= retryAttempts) {
          throw lastError;
        }
        await delay(500 * (attempt + 1));
      }
    }

    if (!upstream) {
      throw lastError ?? new Error("Proxy request failed.");
    }

    const text = await upstream.text();
    const responseHeaders = new Headers();
    const upstreamContentType = upstream.headers.get("content-type");

    if (upstreamContentType) {
      responseHeaders.set("content-type", upstreamContentType);
    }

    return new Response(text || null, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch (error) {
    return Response.json(
      {
        message:
          error instanceof Error
            ? error.message
            : "Proxy request failed.",
      },
      { status: 502 },
    );
  }
}
