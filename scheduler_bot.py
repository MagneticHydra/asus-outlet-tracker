"""ASUS Outlet Tracker's hosted Discord control bot and 15-minute scheduler."""
from __future__ import annotations

import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from github_workflow import GitHubWorkflowClient

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("asus-outlet-bot")

BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
GUILD_ID_RAW = os.getenv("DISCORD_GUILD_ID", "").strip()
CHECK_INTERVAL_MINUTES = max(5, int(os.getenv("CHECK_INTERVAL_MINUTES", "15")))

if not BOT_TOKEN:
    raise SystemExit("DISCORD_BOT_TOKEN is not configured.")

try:
    GUILD_ID = int(GUILD_ID_RAW) if GUILD_ID_RAW else None
except ValueError as exc:
    raise SystemExit("DISCORD_GUILD_ID must be a numeric Discord server ID.") from exc

try:
    workflow_client = GitHubWorkflowClient()
except ValueError as exc:
    raise SystemExit(str(exc)) from exc

intents = discord.Intents.none()
intents.guilds = True

class TrackerBot(commands.Bot):
    async def setup_hook(self) -> None:
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d slash commands to Discord server %s.", len(synced), GUILD_ID)
        else:
            synced = await self.tree.sync()
            log.info("Synced %d global slash commands.", len(synced))


bot = TrackerBot(command_prefix="!", intents=intents)
dispatch_lock = asyncio.Lock()


async def request_tracker_run(source: str) -> dict:
    """Dispatch in a worker thread so GitHub HTTP calls never block Discord."""
    async with dispatch_lock:
        result = await asyncio.to_thread(workflow_client.dispatch_if_idle)
    if result["dispatched"]:
        log.info("Tracker workflow dispatched by %s.", source)
    else:
        run = result.get("run") or {}
        log.info(
            "Skipped %s dispatch; workflow run %s is already %s.",
            source,
            run.get("id", "unknown"),
            run.get("status", "active"),
        )
    return result


@tasks.loop(minutes=CHECK_INTERVAL_MINUTES, reconnect=True)
async def scheduled_tracker_check() -> None:
    try:
        await request_tracker_run("scheduled bot timer")
    except Exception:
        log.exception("Scheduled tracker dispatch failed; the next interval will retry.")


@scheduled_tracker_check.before_loop
async def before_scheduled_tracker_check() -> None:
    await bot.wait_until_ready()


@bot.event
async def on_ready() -> None:
    await bot.change_presence(
        status=discord.Status.online,
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name=f"ASUS outlet • checks every {CHECK_INTERVAL_MINUTES}m",
        ),
    )
    log.info("Discord bot connected as %s (ID %s).", bot.user, bot.user.id if bot.user else "?")
    if not scheduled_tracker_check.is_running():
        scheduled_tracker_check.start()


@bot.tree.command(
    name="check",
    description="Run an ASUS outlet check now (server administrators only).",
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def check_command(interaction: discord.Interaction) -> None:
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "Only server administrators can start a manual tracker check.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        result = await request_tracker_run("Discord /check command")
        if result["dispatched"]:
            message = "The ASUS outlet check was dispatched to GitHub Actions."
        else:
            run = result.get("run") or {}
            url = run.get("html_url")
            message = f"A tracker run is already {run.get('status', 'running')}."
            if url:
                message += f"\n{url}"
        await interaction.followup.send(message, ephemeral=True)
    except Exception as exc:
        log.exception("Manual tracker dispatch failed.")
        await interaction.followup.send(
            f"Could not start the check: {str(exc)[:300]}",
            ephemeral=True,
        )


@bot.tree.command(
    name="trackerstatus",
    description="Show the latest ASUS outlet tracker workflow status.",
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def tracker_status_command(interaction: discord.Interaction) -> None:
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "Only server administrators can view tracker diagnostics.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        runs = await asyncio.to_thread(workflow_client.recent_runs, 5)
        if not runs:
            await interaction.followup.send(
                "No tracker workflow runs were found on the configured branch.",
                ephemeral=True,
            )
            return

        run = runs[0]
        status = str(run.get("status") or "unknown")
        conclusion = run.get("conclusion")
        state = f"{status}" + (f" • {conclusion}" if conclusion else "")
        link = run.get("html_url")
        message = f"**Latest tracker run:** {state}"
        if run.get("created_at"):
            message += f"\nStarted: {run['created_at']}"
        if link:
            message += f"\n{link}"
        await interaction.followup.send(message, ephemeral=True)
    except Exception as exc:
        log.exception("Could not retrieve tracker status.")
        await interaction.followup.send(
            f"Could not retrieve status: {str(exc)[:300]}",
            ephemeral=True,
        )


def main() -> None:
    log.info(
        "Starting hosted scheduler for %s / %s on ref %s; interval=%d minutes.",
        workflow_client.repository,
        workflow_client.workflow,
        workflow_client.ref,
        CHECK_INTERVAL_MINUTES,
    )
    bot.run(BOT_TOKEN)


if __name__ == "__main__":
    main()
