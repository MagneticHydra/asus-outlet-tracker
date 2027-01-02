const token = process.env.DISCORD_BOT_TOKEN;
const applicationId = process.env.DISCORD_APPLICATION_ID;
const guildId = process.env.DISCORD_GUILD_ID;

if (!token || !applicationId) {
  throw new Error("Set DISCORD_BOT_TOKEN and DISCORD_APPLICATION_ID before running.");
}
if (guildId && !/^\d{17,20}$/.test(guildId)) {
  throw new Error("DISCORD_GUILD_ID must be a valid Discord server ID.");
}

const commands = [
  {
    name: "help",
    description: "Show Nakime's commands and how to use the tracker",
    type: 1,
    integration_types: [0],
    contexts: [0],
  },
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
    options: [
      {
        type: 3,
        name: "category",
        description: "Choose the ASUS product family first",
        required: true,
        choices: [
          { name: "Vivobook", value: "vivobook" },
          { name: "Zenbook", value: "zenbook" },
          { name: "TUF", value: "tuf" },
          { name: "ROG", value: "rog" },
          { name: "All-in-One (AIO)", value: "aio" },
          { name: "Other", value: "other" },
        ],
      },
      { type: 3, name: "model", description: "Choose a model from the selected family", required: true, autocomplete: true, min_length: 2, max_length: 80 },
    ],
    integration_types: [0],
    contexts: [0],
  },
  {
    name: "unwatch",
    description: "Remove a model from your personal watchlist",
    type: 1,
    options: [
      {
        type: 3,
        name: "category",
        description: "Choose the saved model's product family",
        required: true,
        choices: [
          { name: "Vivobook", value: "vivobook" },
          { name: "Zenbook", value: "zenbook" },
          { name: "TUF", value: "tuf" },
          { name: "ROG", value: "rog" },
          { name: "All-in-One (AIO)", value: "aio" },
          { name: "Other", value: "other" },
        ],
      },
      { type: 3, name: "model", description: "Choose a saved model from that family", required: true, autocomplete: true, min_length: 2, max_length: 80 },
    ],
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

const headers = {
  Authorization: `Bot ${token}`,
  "Content-Type": "application/json",
};

if (guildId) {
  // Remove the earlier global copies so Discord does not show every command twice.
  const clearGlobal = await fetch(
    `https://discord.com/api/v10/applications/${applicationId}/commands`,
    { method: "PUT", headers, body: JSON.stringify([]) },
  );
  if (!clearGlobal.ok) {
    const detail = await clearGlobal.text();
    throw new Error(`Could not clear duplicate global commands (${clearGlobal.status}): ${detail}`);
  }
  console.log("Cleared global command copies.");
}

const endpoint = guildId
  ? `https://discord.com/api/v10/applications/${applicationId}/guilds/${guildId}/commands`
  : `https://discord.com/api/v10/applications/${applicationId}/commands`;

const response = await fetch(endpoint, {
  method: "PUT",
  headers,
  body: JSON.stringify(commands),
});

if (!response.ok) {
  const detail = await response.text();
  throw new Error(`Discord command registration failed (${response.status}): ${detail}`);
}

const registered = await response.json();
console.log(`Registered ${registered.length} ${guildId ? "guild-specific" : "global"} commands:`, registered.map((command) => command.name).join(", "));
