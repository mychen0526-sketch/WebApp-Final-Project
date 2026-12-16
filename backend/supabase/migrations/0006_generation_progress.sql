-- Live generation progress, readable from any server instance. Run after 0005.
--
-- On AWS Lambda the generation runs in a different instance from the SSE stream the browser
-- follows, so the in-memory ProgressHub is not visible there. The generation job writes
-- {stage, threads} here (stage: copy → card → image → save; threads: the Threads caption so far)
-- and the stream reads it back, so the four steps and the copy appear as they happen.
-- Cleared when the run ends. Without this column the app still works, only without live steps.

alter table public.posts add column if not exists generation_progress jsonb;
