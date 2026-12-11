-- 品牌版型: remember the card style and copy language a user's new posts start with, so an account
-- (e.g. @belld.ai, BellD 編輯風 + English) keeps its Instagram look across logins and devices.
--   card_style        index into the frontend STYLES / backend design.COLOR_SCHEMES (4 = BellD 編輯風)
--   default_language  zh | en | both

alter table public.user_settings add column if not exists card_style smallint
  check (card_style is null or card_style between 0 and 4);

alter table public.user_settings add column if not exists default_language text
  check (default_language is null or default_language in ('zh', 'en', 'both'));
