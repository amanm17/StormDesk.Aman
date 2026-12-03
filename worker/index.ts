/**
 * StormDesk Worker: serves the built site, and on a schedule asks GitHub to run the data
 * refresh. GitHub's own scheduler often runs hours late or skips; Cloudflare cron triggers
 * fire on time. If GH_TOKEN is not set, the scheduled handler does nothing and GitHub's
 * schedule remains the only trigger.
 *
 * GH_TOKEN: a fine-grained GitHub token limited to this repository with
 * "Actions: Read and write". Set it with `npx wrangler secret put GH_TOKEN`.
 */
interface Env {
  ASSETS: { fetch: (request: Request) => Promise<Response> };
  GH_TOKEN?: string;
  GH_REPO: string;
  GH_WORKFLOW: string;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    return env.ASSETS.fetch(request);
  },

  async scheduled(_event: unknown, env: Env): Promise<void> {
    if (!env.GH_TOKEN) return;
    const res = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${env.GH_WORKFLOW}/dispatches`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'stormdesk-worker',
      },
      body: JSON.stringify({ ref: 'main' }),
    });
    if (res.status !== 204) {
      console.error(`refresh dispatch failed: ${res.status} ${await res.text()}`);
    }
  },
};
