-- AI View Friday review (8 Dec 2026, his request): Friday 16:15 IST = 10:45 UTC.
-- Run once in the Supabase SQL Editor after the ai-review.yml workflow is on main.
select cron.unschedule('fno-ai-review') where exists (select 1 from cron.job where jobname = 'fno-ai-review');
select cron.schedule('fno-ai-review', '45 10 * * 5', $$select public.dispatch_workflow('ai-review.yml', false)$$);
