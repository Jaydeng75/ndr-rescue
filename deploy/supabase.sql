-- One-time setup, run as `postgres` after the tables exist. See README.md.
--   psql "$ADMIN_URL" -v app_url=https://your-app.vercel.app -v tick_secret=... -f deploy/supabase.sql
CREATE EXTENSION IF NOT EXISTS pg_cron;
CREATE EXTENSION IF NOT EXISTS pg_net;

SELECT format($job$ SELECT net.http_post(url := %L, headers := jsonb_build_object('Authorization', %L), timeout_milliseconds := 60000) $job$,
              :'app_url' || '/api/jobs/tick', 'Bearer ' || :'tick_secret') AS call \gset

-- Every minute: the feed, reminders and calls.
SELECT cron.schedule('ndr-tick', '* * * * *', :'call');
-- Every 10 seconds, but only while a saved write is waiting for the TMS.
SELECT cron.schedule('ndr-pending-writes', '10 seconds', :'call' || $$ WHERE EXISTS(SELECT 1 FROM ndr.writes WHERE status='pending') $$);
-- Keep the scheduler's own log small.
SELECT cron.schedule('ndr-tidy', '17 * * * *', $$ DELETE FROM cron.job_run_details WHERE end_time < now() - interval '1 day' $$);
