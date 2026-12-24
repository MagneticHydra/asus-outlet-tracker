const token = process.env.DISCORD_BOT_TOKEN;
const applicationId = process.env.DISCORD_APPLICATION_ID;

if (!token || !applicationId) {
  throw new Error("Set DISCORD_BOT_TOKEN and DISCORD_APPLICATION_ID before running.");
}

const commands = [
  {
    name: "check",
    description: "Run an ASUS outlet check now",
    type: 1,
    default_member_permissions: "8",
    integration_types: [0],
    contexts: [0],
  },
  {
    name: "trackerstatus",
    description: "Show the latest ASUS outlet tracker status",
    type: 1,
    default_member_permissions: "8",
    integration_types: [0],
    contexts: [0],
  },
  {
    name: "watch",
    description: "Get personal DMs when a model gets a tracker update",
    type: 1,
    options: [{ type: 3, name: "model", description: "Model name or ASUS product code", required: true, min_length: 2, max_length: 80 }],
    integration_types: [0],
    contexts: [0],
  },
  {
    name: "unwatch",
    description: "Remove a model from your personal watchlist",
    type: 1,
    options: [{ type: 3, name: "model", description: "The exact model name or product code you saved", required: true, min_length: 2, max_length: 80 }],
    integration_types: [0],
    contexts: [0],
  },
  {
    name: "watchlist",
    description: "Show your personal ASUS model watchlist",
    type: 1,
    integration_types: [0],
    contexts: [0],
  },
];

const response = await fetch(
  `https://discord.com/api/v10/applications/${applicationId}/commands`,
  {
    method: "PUT",
    headers: {
      Authorization: `Bot ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(commands),
  },
);

if (!response.ok) {
  const detail = await response.text();
  throw new Error(`Discord command registration failed (${response.status}): ${detail}`);
}

console.log("Registered commands:", (await response.json()).map((command) => command.name).join(", "));
