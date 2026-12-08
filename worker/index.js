// Cloudflare Worker: runs the "Update air quality data" GitHub workflow every
// 15 minutes (GitHub's own scheduler is often hours late on free repos).
//
// Settings (Worker → Settings → Variables and Secrets, or wrangler.toml):
//   REPO          variable  coreyawill-pcc/cully-air-live
//   WORKFLOW      variable  update-data.yml
//   BRANCH        variable  main
//   GITHUB_TOKEN  secret    fine-grained token: this repo only, "Actions: Read and write"
//   RUN_KEY       secret    any passphrase you choose (optional, enables ?run=)
//
// Opening the Worker's URL shows the last run's result. Add ?run=<RUN_KEY> to
// start the workflow right away (handy just before a presentation).

async function dispatch(env) {
  const url = `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`;
  const r = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "cully-air-live-cron",
    },
    body: JSON.stringify({ ref: env.BRANCH || "main" }),
  });
  // GitHub answers 204 (or 200 with run details on newer API versions) on success
  const ok = r.status === 204 || r.status === 200;
  const detail = ok ? "" : (await r.text()).slice(0, 300);
  if (!ok) console.log("dispatch failed", r.status, detail);
  return { ok, status: r.status, detail, at: new Date().toISOString() };
}

async function lastRun(env) {
  const r = await fetch(
    `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/runs?per_page=1`,
    { headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
                 "User-Agent": "cully-air-live-cron" } });
  if (!r.ok) return { error: `GitHub returned ${r.status}` };
  const run = (await r.json()).workflow_runs?.[0];
  return run ? { started: run.created_at, event: run.event, status: run.status,
                 conclusion: run.conclusion, url: run.html_url } : { note: "no runs yet" };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },

  async fetch(request, env) {
    const u = new URL(request.url);
    if (u.pathname !== "/") return new Response("Not found", { status: 404 });
    const run = u.searchParams.get("run");
    const body = env.RUN_KEY && run === env.RUN_KEY
      ? { dispatched: await dispatch(env) }
      : { last_run: await lastRun(env), ...(run ? { note: "run key not accepted" } : {}) };
    return new Response(JSON.stringify(body, null, 2),
      { headers: { "content-type": "application/json; charset=utf-8" } });
  },
};
