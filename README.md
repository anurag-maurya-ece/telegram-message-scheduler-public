# Telegram Message Scheduler

Schedule a text message once, daily at a specific time, or at a repeating interval. The bot sends it to a Telegram group you enable. All times are in India Standard Time (IST).

## Setup

1. Create a bot with [BotFather](https://t.me/BotFather). Copy `.env.example` to `.env` and set `BOT_TOKEN` and `ADMIN_IDS` (comma-separated numeric Telegram user IDs). Keep the token in your local `.env`.
2. Install the dependencies and start the bot with Python 3.11.

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   .\.venv\Scripts\python -m bot.main
   ```

3. Add the bot to your target group as an admin so it can verify group permissions. While signed in as a user who is both in `ADMIN_IDS` and a group admin, run `/enable_schedule` in that group. Run `/disable_schedule` there to pause that group's schedules and disable future posting. Re-enable the group before manually resuming its schedules.
4. Open a private chat with the bot, use `/new` and follow the prompts. The bot shows the destination, first run, repeat interval and exact text before you confirm.

| Schedule | Input |
| --- | --- |
| Once | `YYYY-MM-DD HH:MM` with a future date in IST |
| Daily | `daily 09:00` to send every day at 9 AM IST |
| Repeating | `every 30m`, `every 2h` or `every 7d`. The first run is one interval after you enter the schedule. |

Use `/schedules` to see your schedule IDs and status. Use `/pause <id>`, `/resume <id>` or `/delete <id>` to manage a saved schedule. Use `/cancel` to discard a draft. Messages are plain text and link previews are disabled. Repeating intervals start at 15 minutes.

## Reliability

Run one bot process per token and keep it online for on-time delivery. SQLite persists confirmed schedules in `data/bot.sqlite3` by default. If a delivery became due while the bot was offline or paused, it can post once on restart or resume and then return to its original cadence. Missed repeats are never replayed in a batch for the same schedule.

The bot honors Telegram's retry delay and spaces group posts at least one second apart. Other Telegram delivery errors pause the schedule and notify its owner when possible. If the process stops during a send, check the target group before resuming the interrupted schedule to avoid a duplicate. A post already being sent may still arrive if you disable the group at that moment.

## Docker

```sh
docker build -t telegram-scheduler .
docker run --rm --env-file .env -v study-bot-data:/app/data telegram-scheduler
```

Existing study-bot databases can be reused. Enable each group explicitly for the scheduler. TeraBox variables from the old setup can be removed from your local `.env`.

## Deploy on Render Free

[Deploy to Render](https://render.com/deploy?repo=https://github.com/anurag-maurya-ece/telegram-message-scheduler-public)

1. Create a [Supabase Free](https://supabase.com/pricing) project or use an existing PostgreSQL database. In Supabase, open **Connect → Session pooler** and copy the connection URI (port 5432). Fill in your database password and append `?sslmode=require` (or `&sslmode=require` if the URI already has a query). URL-encode special characters in the password. The bot initializes the `telegram_scheduler` schema. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres)
2. Stop the local polling bot if you are using the same Telegram token. To carry over your local groups and schedules, temporarily add your destination `DATABASE_URL` to local `.env`. After installing the current dependencies, run `python -m bot.migrate_to_postgres` with the project's virtual environment. The migration requires an empty destination and preserves schedule IDs. Remove `DATABASE_URL` from local `.env` once the copy finishes.
3. In [Render](https://dashboard.render.com/), choose **New → Blueprint**, authorize access to this GitHub repository, and select its `main` branch. The included `render.yaml` creates a **Free Docker web service**. Set `BOT_TOKEN`, `ADMIN_IDS`, and `DATABASE_URL` when prompted. Render generates the webhook and scheduler secrets. Once Render is live, check that `/health` returns `ok`. The bot automatically registers its Telegram webhook. [Render Blueprint guide](https://render.com/docs/infrastructure-as-code)
4. In [cron-job.org](https://console.cron-job.org/), create a job that runs **every minute**. Set the request method to **POST**, the URL to `https://<render-host>/tasks/tick`, and the request header `Authorization` to `Bearer <SCHEDULER_SECRET>` using the value shown in Render. A test run should return HTTP 202. The cron trigger checks for due messages even when nobody is chatting with the bot. [Cron job setup](https://docs.cron-job.org/creating-cron-jobs.html)
5. Run `/enable_schedule` in the target group, then `/new` in private chat and make a one-time test schedule a few minutes ahead. Verify the message arrives and `/schedules` shows it as sent.

Render Free can sleep during inactivity. The first request after sleep can be delayed
or time out, and the next cron trigger can pick up overdue schedules. Confirmed
schedules persist in PostgreSQL. Finish or restart any open draft after a redeploy.
The local SQLite file stays on your machine. [Render Free limits](https://render.com/docs/free)

### Deploy on a VM

On a VM with Docker installed, clone the repository and create a local `.env` from
`.env.example`. Set the bot token and admin IDs on the VM.

```sh
docker build -t telegram-scheduler .
docker run -d --name telegram-scheduler --restart unless-stopped \
  --env-file .env -v study-bot-data:/app/data telegram-scheduler
docker logs --tail 30 telegram-scheduler
```

Stop your local polling process before starting the VM container with the same token.
If you already have schedules, stop the local bot and transfer its SQLite database
separately to the VM's persistent volume before starting the container. Keep the
`.env` and SQLite database out of the Git repository.
