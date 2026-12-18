const API = "https://api.github.com";
const OWNER = "MagneticHydra";
const REPOSITORY = "asus-outlet-tracker";
const WORKFLOW = "test-scraper.yml";
const BRANCH = "main";

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function hexToBytes(hex, expectedBytes) {
  if (
    typeof hex !== "string" ||
    !new RegExp("^[0-9a-f]{" + expectedBytes * 2 + "}$", "i").test(hex)
  ) {
    throw new Error("Invalid hexadecimal value");
  }
  const out = new Uint8Array(expectedBytes);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

async function verifyDiscordRequest(request, rawBody, publicKey) {
  const signature = request.headers.get("X-Signature-Ed25519");
  const timestamp = request.headers.get("X-Signature-Timestamp");
  if (!signature || !timestamp || !publicKey) return false;

  try {
    const key = await crypto.subtle.importKey(
      "raw",
      hexToBytes(publicKey, 32),
      { name: "Ed25519" },
      false,
      ["verify"],
    );
    const message = new TextEncoder().encode(timestamp + rawBody);
    return await crypto.subtle.verify(
      { name: "Ed25519" },
      key,
      hexToBytes(signature, 64),
      message,
    );
  } catch {
    return false;
  }
}

function githubHeaders(env) {
  if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN secret is missing");
  return {
    Accept: "application/vnd.github+json",
    Authorization: "Bearer " + env.GITHUB_TOKEN,
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "asus-outlet-tracker",
  };
}

async function recentRuns(env) {
  const url =
    API + "/repos/" + OWNER + "/" + REPOSITORY +
    "/actions/workflows/" + WORKFLOW + "/runs?branch=" + BRANCH + "&per_page=10";
  const response = await fetch(url, { headers: githubHeaders(env) });
  if (!response.ok) {
    throw new Error("GitHub run lookup failed (HTTP " + response.status + ")");
  }
  const data = await response.json();
  return Array.isArray(data.workflow_runs) ? data.workflow_runs : [];
}

async function dispatchIfIdle(env) {
  const runs = await recentRuns(env);
  const active = runs.find(
    (run) => run.status === "queued" || run.status === "in_progress",
  );
  if (active) return { dispatched: false, active };

  const response = await fetch(
    API + "/repos/" + OWNER + "/" + REPOSITORY +
      "/actions/workflows/" + WORKFLOW + "/dispatches",
    {
      method: "POST",
      headers: {
        ...githubHeaders(env),
        "content-type": "application/json",
      },
      body: JSON.stringify({ ref: BRANCH }),
    },
  );

  if (response.status !== 204) {
    throw new Error("GitHub workflow dispatch failed (HTTP " + response.status + ")");
  }
  return { dispatched: true };
}

async function sendInteractionFollowup(applicationId, token, content) {
  const response = await fetch(
    "https://discord.com/api/v10/webhooks/" + applicationId + "/" + token,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        content,
        allowed_mentions: { parse: [] },
      }),
    },
  );
  if (!response.ok) {
    console.error("Discord follow-up failed:", response.status);
  }
}

async function handleInteraction(interaction, env, ctx) {
  if (interaction.type === 1) return json({ type: 1 });

  if (interaction.type !== 2) {
    return json({ type: 4, data: { content: "Unsupported interaction." } });
  }

  const permissions = BigInt(interaction.member?.permissions || "0");
  if ((permissions & 8n) !== 8n) {
    return json({
      type: 4,
      data: {
        content: "Only server administrators can use tracker controls.",
        flags: 64,
      },
    });
  }

  const command = interaction.data?.name;
  if (command !== "check" && command !== "trackerstatus") {
    return json({
      type: 4,
      data: { content: "Unknown command.", flags: 64 },
    });
  }

  ctx.waitUntil((async () => {
    let message;
    try {
      if (command === "check") {
        const result = await dispatchIfIdle(env);
        if (result.dispatched) {
          message = "ASUS outlet check dispatched successfully.";
        } else {
          const run = result.active;
          message = "A tracker run is already " + run.status + ".";
          if (run.html_url) message += "\n" + run.html_url;
        }
      } else {
        const runs = await recentRuns(env);
        if (!runs.length) {
          message = "No tracker workflow runs were found.";
        } else {
          const run = runs[0];
          message = "Latest tracker run: **" + run.status +
            (run.conclusion ? " • " + run.conclusion : "") + "**";
          if (run.created_at) message += "\nStarted: " + run.created_at;
          if (run.html_url) message += "\n" + run.html_url;
        }
      }
    } catch (error) {
      console.error("Interaction failed:", error);
      message = "Tracker request failed: " +
        String(error.message || error).slice(0, 250);
    }

    await sendInteractionFollowup(
      env.DISCORD_APPLICATION_ID,
      interaction.token,
      message,
    );
  })());

  return json({ type: 5, data: { flags: 64 } });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return json({
        ok: true,
        service: "asus-outlet-tracker-scheduler",
      });
    }

    if (request.method !== "POST" || url.pathname !== "/discord") {
      return json({ error: "Not found" }, 404);
    }

    const rawBody = await request.text();
    const valid = await verifyDiscordRequest(
      request,
      rawBody,
      env.DISCORD_PUBLIC_KEY,
    );
    if (!valid) {
      return json({ error: "Invalid request signature" }, 401);
    }

    let interaction;
    try {
      interaction = JSON.parse(rawBody);
    } catch {
      return json({ error: "Invalid JSON" }, 400);
    }

    return handleInteraction(interaction, env, ctx);
  },

  async scheduled(controller, env, ctx) {
    ctx.waitUntil((async () => {
      try {
        const result = await dispatchIfIdle(env);
        if (result.dispatched) {
          console.log("Scheduled ASUS outlet workflow dispatch succeeded.");
        } else {
          console.log(
            "Skipped scheduled dispatch; workflow run " +
              result.active.id + " is already active.",
          );
        }
      } catch (error) {
        console.error("Scheduled workflow dispatch failed:", error);
        throw error;
      }
    })());
  },
};
