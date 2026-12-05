// Headless Playwright smoke suite for the built Curator UI (ui/dist).
// Serves ui/dist on a local ephemeral port and intercepts /v1/** with OpenAPI-accurate fixtures,
// verifying every primary route, Inbox triage, role gating, 404 handling, command palette,
// mobile layout, and zero console/page errors.
import assert from "node:assert/strict";
import { createReadStream, existsSync, statSync } from "node:fs";
import http from "node:http";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const here = dirname(fileURLToPath(import.meta.url));
const distDir = resolve(here, "../dist");
assert.ok(existsSync(join(distDir, "index.html")), "ui/dist/index.html missing — run `npm run build` first");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
  ".json": "application/json",
};

function startStaticServer() {
  return new Promise((resolveServer) => {
    const server = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      const candidate = resolve(distDir, "." + urlPath);
      const file =
        candidate.startsWith(distDir) && existsSync(candidate) && statSync(candidate).isFile()
          ? candidate
          : join(distDir, "index.html");
      res.writeHead(200, { "Content-Type": MIME[extname(file)] || "application/octet-stream" });
      createReadStream(file).pipe(res);
    });
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolveServer({ server, url: `http://127.0.0.1:${addr.port}` });
    });
  });
}

const NOW = "2026-12-05T00:00:00Z";
const DAY = "2026-12-04";

function makeFixtures(role = "admin") {
  const suggestionSummary = {
    id: "sug-1",
    source: "gap_cluster",
    status: "open",
    title: "Clarify net revenue definition",
    summary: "Three agents hit ambiguity around refunded orders in net revenue.",
    evidence_count: 3,
    distinct_users: 2,
    distinct_sessions: 3,
    change_count: 1,
    pending_changes: 1,
    drafted: true,
    draft_note: null,
    created_at: NOW,
    updated_at: NOW,
  };

  const suggestionDetail = {
    ...suggestionSummary,
    dismiss_reason: null,
    resolved_by: null,
    resolved_at: null,
    draft_model: "anthropic:claude-sonnet-5-5",
    signal_kinds: [{ kind: "context_gap", count: 3 }],
    evidence_truncated: false,
    evidence: [
      {
        session_id: "sess-1",
        turn_seq: 1,
        client: "claude-desktop",
        user_label: "user-1",
        question: "What was net revenue last month?",
        sensitive: false,
        redaction: null,
        started_at: NOW,
        signals: [
          {
            id: "sig-1",
            kind: "context_gap",
            summary: "Missing rule on whether refunded orders are excluded.",
            created_at: NOW,
          },
        ],
      },
    ],
    changes: [
      {
        id: "chg-1",
        ord: 0,
        op: "update_item",
        item_type: "metric",
        target_key: "metrics/net_revenue.md",
        target_managed_by: "ui",
        target_asset: null,
        proposed_key: null,
        proposed_body: "# Net revenue\n\nSum of order totals excluding refunded orders.\n",
        proposed_meta: { owner: "finance" },
        current_body: "# Net revenue\n\nSum of order totals.\n",
        current_meta: { owner: "finance" },
        rationale: "Explicitly exclude refunded orders from net revenue.",
        status: "pending",
        decided_by: null,
        decided_at: null,
        result: null,
        diff: {
          key: "metrics/net_revenue.md",
          from_seq: 1,
          to_seq: 2,
          additions: 1,
          deletions: 1,
          meta_changed: false,
          unified: "--- a/metrics/net_revenue.md\n+++ b/metrics/net_revenue.md\n@@ -1,3 +1,3 @@\n # Net revenue\n \n-Sum of order totals.\n+Sum of order totals excluding refunded orders.\n",
        },
      },
    ],
  };

  let acceptedCalls = 0;

  return {
    getAcceptedCalls: () => acceptedCalls,
    handle(method, path) {
      if (path === "/v1/me") {
        return {
          auth: "session",
          workspace_id: "00000000-0000-0000-0000-000000000001",
          workspace_slug: "jaffle",
          workspace_name: "Jaffle Shop",
          user_id: "00000000-0000-0000-0000-000000000002",
          email: "curator@jaffle.test",
          name: "Alex Curator",
          role,
          csrf_token: "csrf-test",
        };
      }
      if (path === "/v1/connect") {
        return {
          mcp_url: "http://127.0.0.1/mcp",
          oauth: false,
          provider: null,
          public: false,
        };
      }
      if (path === "/v1/suggestions") {
        const list = acceptedCalls > 0 ? [] : [suggestionSummary];
        return { suggestions: list, total: list.length };
      }
      if (path === "/v1/suggestions/sug-1") {
        return suggestionDetail;
      }
      if (method === "POST" && path === "/v1/suggestions/sug-1/changes/chg-1/accept") {
        acceptedCalls += 1;
        return {
          change: { ...suggestionDetail.changes[0], status: "accepted" },
          suggestion: { ...suggestionSummary, status: "applied", pending_changes: 0 },
        };
      }
      if (path === "/v1/proposals") return { proposals: [] };
      if (path === "/v1/changes") {
        return {
          changes: [
            {
              key: "metrics/net_revenue.md",
              type: "metric",
              kind: "modified",
              managed_by: "ui",
              from_seq: 1,
              to_seq: 2,
              diff: {
                key: "metrics/net_revenue.md",
                from_seq: 1,
                to_seq: 2,
                additions: 1,
                deletions: 1,
                meta_changed: false,
                unified: "-Sum of order totals.\n+Sum of order totals excluding refunded orders.\n",
              },
            },
          ],
        };
      }
      if (path === "/v1/releases") {
        return {
          total: 1,
          limit: 100,
          offset: 0,
          releases: [
            {
              id: "rel-1",
              seq: 1,
              kind: "published",
              is_current: true,
              note: "Initial release",
              item_count: 1,
              parent_release_id: null,
              ref: null,
              created_by: "curator@jaffle.test",
              created_at: NOW,
            },
          ],
        };
      }
      if (path === "/v1/items") {
        return {
          total: 1,
          limit: 200,
          offset: 0,
          items: [
            {
              key: "metrics/net_revenue.md",
              type: "metric",
              state: "published",
              scope_kind: "workspace",
              managed_by: "ui",
              source_key: null,
              published_seq: 1,
              current_seq: 2,
              has_changes: true,
              updated_at: NOW,
              usage: { served_30d: 14, thumbs_up: 10, thumbs_down: 1 },
            },
          ],
        };
      }
      if (path === "/v1/observability/summary") {
        return {
          days: 14,
          total_sessions: 12,
          sessions_per_day: [{ day: DAY, client: "claude-desktop", sessions: 3 }],
          top_tools: [{ tool: "query_metrics", calls: 18, errors: 0, avg_latency_ms: 180 }],
          signals_by_kind: [{ kind: "context_gap", count: 3 }],
          feedback: {
            positive: 18,
            negative: 2,
            human_positive: 12,
            human_negative: 1,
            agent_positive: 6,
            agent_negative: 1,
          },
          most_served_items: [
            { key: "metrics/net_revenue.md", type: "metric", served: 14, thumbs_up: 10, thumbs_down: 1 },
          ],
        };
      }
      if (path === "/v1/observability/analytics") {
        return {
          days: 14,
          headline: {
            questions: 24,
            people: 4,
            answered_rate: 0.96,
            thumbs_up_rate: 0.9,
            governed_rate: 0.75,
            p95_latency_ms: 420,
            adherence_rate: 0.95,
          },
          quality: {
            caveat_rate: 0.1,
            doubt_rate: 0.04,
            low_confidence_rate: 0.05,
            by_client: [],
            per_week: [],
            recent_negative: [],
          },
          adoption: {
            people: 4,
            new_people: 1,
            returning_people: 3,
            clients: [{ client: "claude-desktop", questions: 24, people: 4 }],
            per_day: [{ day: DAY, questions: 6, people: 3 }],
            people_per_week: [],
          },
          grounding: {
            answered: 23,
            with_context: 22,
            governed: 18,
            sql_only: 5,
            no_data: 1,
            gaps_flagged: 2,
            top_metrics: [],
            top_tables: [],
            unserved: [],
            unserved_count: 0,
          },
          performance: {
            p95_per_day: [{ day: DAY, p95_ms: 420 }],
            tools: [],
            connections: [],
            slowest: [],
          },
          adherence: {
            rules: [],
            by_client: [],
            recent: [],
          },
        };
      }
      if (path === "/v1/golden-queries/usage") return { days: 30, golden_queries: [] };
      if (path === "/v1/sessions") {
        return {
          total: 1,
          limit: 50,
          offset: 0,
          sessions: [
            {
              id: "sess-1",
              client: "claude-desktop",
              status: "completed",
              user_email: "curator@jaffle.test",
              question: "What was net revenue last month?",
              turn_count: 1,
              signal_count: 1,
              sensitive: false,
              started_at: NOW,
              updated_at: NOW,
            },
          ],
        };
      }
      if (path === "/v1/turns") {
        return {
          total: 1,
          limit: 50,
          offset: 0,
          turns: [
            {
              id: "turn-1",
              session_id: "sess-1",
              client: "claude-desktop",
              status: "answered",
              question: "What was net revenue last month?",
              answer_summary: "Net revenue was $42,100.",
              confidence: "high",
              signal_count: 1,
              created_at: NOW,
            },
          ],
        };
      }
      if (path === "/v1/assets") {
        return {
          total: 1,
          limit: 500,
          offset: 0,
          assets: [
            {
              id: "asset-1",
              connection: "jaffle",
              kind: "table",
              name: "orders",
              fqn: "main.orders",
              data_type: null,
              has_doc: true,
              doc_item_key: "assets/main.orders.md",
              endorsed: true,
              excluded_from_ai: false,
              dropped: false,
              primary: null,
              also_described_by: [],
              children: [],
            },
          ],
        };
      }
      if (path === "/v1/connections") return [];
      if (path === "/v1/connection-kinds") return [];
      if (path === "/v1/sources") return [];
      if (path === "/v1/source-kinds") return [];
      if (path === "/v1/evals/suites") return [];
      if (path === "/v1/evals/runs") return [];
      if (path === "/v1/llm-connections") {
        return { encryption_configured: true, connections: [], deployment: null, effective: null };
      }
      if (path === "/v1/members") {
        return {
          oidc_configured: false,
          provider: null,
          creates_accounts: false,
          members: [
            { id: "u-1", email: "curator@jaffle.test", name: "Alex Curator", role: "admin", status: "active", created_at: NOW },
          ],
          sign_in: { provision: "invite_only", allowed_domains: [] },
        };
      }
      if (path === "/v1/tokens") return { tokens: [], policy: { max_days: 90 } };
      if (path === "/v1/tokens/apps") return [];
      if (path === "/v1/jobs") return [];
      if (path === "/v1/settings/limits") return [];
      if (path === "/v1/settings/deployment") return { groups: [] };
      if (path === "/v1/secret-policy") return { mode: "store", allow: [] };
      if (path === "/v1/agent-instructions") return { base: "", key: "agent.md", max_chars: 8000 };
      return {};
    },
  };
}

async function attachApiMock(page, fixtures) {
  await page.route("**/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const body = fixtures.handle(req.method(), url.pathname);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
}

const { server, url: baseUrl } = await startStaticServer();
const browser = await chromium.launch({ executablePath: process.env.PW_CHROMIUM || undefined });

try {
  // 1. Desktop admin/curator smoke across every primary route + Inbox accept + 404 + Cmd+K
  {
    const fixtures = makeFixtures("admin");
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(`console.error: ${msg.text()}`);
    });
    await attachApiMock(page, fixtures);

    try {
      // Dashboard
      await page.goto(`${baseUrl}/dashboard`, { waitUntil: "networkidle" });
      await page.getByText("Jaffle Shop").first().waitFor();

      // Inbox triage + accept flow
      await page.goto(`${baseUrl}/inbox`, { waitUntil: "networkidle" });
      await page.getByText("Clarify net revenue definition").first().waitFor();
      const acceptBtn = page.getByRole("button", { name: /^Accept/i }).first();
      await acceptBtn.click();
      await page.waitForTimeout(250);
      assert.equal(fixtures.getAcceptedCalls(), 1, "clicking Accept should call POST /v1/suggestions/.../accept");

      // Visit every remaining primary route
      for (const route of [
        "/connect",
        "/library",
        "/catalog",
        "/releases",
        "/sessions",
        "/observability",
        "/evals",
        "/sources",
        "/connections",
        "/settings",
      ]) {
        await page.goto(`${baseUrl}${route}`, { waitUntil: "networkidle" });
        await page.locator("main").waitFor();
      }

      // Command palette shortcut
      await page.keyboard.press(process.platform === "darwin" ? "Meta+k" : "Control+k");
      await page.getByPlaceholder(/search|jump/i).first().waitFor();
      await page.keyboard.press("Escape");

      // 404 NotFound view
      await page.goto(`${baseUrl}/definitely-not-a-real-route`, { waitUntil: "networkidle" });
      await page.getByText("Page not found").waitFor();

      assert.deepEqual(errors, [], `Unexpected browser errors on desktop smoke:\n${errors.join("\n")}`);
    } catch (err) {
      if (errors.length) console.error("Captured browser errors:\n" + errors.join("\n"));
      console.error("Page text snapshot:\n" + (await page.locator("body").innerText().catch(() => "")).slice(0, 600));
      throw err;
    } finally {
      await page.close();
    }
  }

  // 2. Role gating: explorer is blocked from /inbox
  {
    const fixtures = makeFixtures("explorer");
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    await attachApiMock(page, fixtures);

    await page.goto(`${baseUrl}/inbox`, { waitUntil: "networkidle" });
    await page.getByText("This page is for curators.").waitFor();
    await page.goto(`${baseUrl}/connect`, { waitUntil: "networkidle" });
    await page.getByText("MCP server address").waitFor();
    await page.getByText("Prompt for your AI agent").waitFor();
    assert.deepEqual(errors, [], `Unexpected browser errors on role-gate check:\n${errors.join("\n")}`);
    await page.close();
  }

  // 3. Mobile viewport (390x844): no horizontal overflow
  {
    const fixtures = makeFixtures("admin");
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    await attachApiMock(page, fixtures);

    await page.goto(`${baseUrl}/dashboard`, { waitUntil: "networkidle" });
    await page.locator("main").waitFor();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    assert.equal(overflow, false, "Mobile /dashboard should not horizontally overflow");
    await page.getByRole("button", { name: /open navigation/i }).click();
    await page.getByText("Jaffle Shop").first().waitFor();
    assert.deepEqual(errors, [], `Unexpected browser errors on mobile smoke:\n${errors.join("\n")}`);
    await page.close();
  }

  console.log("ui smoke e2e: all checks passed");
} finally {
  await browser.close();
  server.close();
}
