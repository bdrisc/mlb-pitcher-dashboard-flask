// Local-only helper: fetch a single official HTML page, not video bytes.
// Same request method as the standalone Video Scouting application.
const playId = process.argv[2] || "";
const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const limit = 256000;

async function main() {
  if (!valid.test(playId) || process.argv.length !== 3) return 1;
  const response = await fetch(
    "https://baseballsavant.mlb.com/sporty-videos?playId=" + playId,
    {
      headers: { Accept: "text/html" },
      redirect: "error",
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok || !response.headers.get("content-type")?.includes("text/html")) return 1;
  const reader = response.body?.getReader();
  if (!reader) return 1;
  const chunks = [];
  let bytes = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > limit) return 1;
      chunks.push(value);
    }
  } finally {
    await reader.cancel().catch(() => undefined);
  }
  process.stdout.write(Buffer.concat(chunks));
  return 0;
}

try {
  process.exitCode = await main();
} catch (_) {
  process.exitCode = 1;
}
